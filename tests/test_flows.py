"""Run with python -m unittest discover -s tests."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bilgi import auth, config, db, game, pool, reset_pin, wordcodes
from bilgi.main import app, manager
from bilgi.rooms import Player, Room, RoomManager, bot_delay


class FinalStandings(unittest.IsolatedAsyncioTestCase):
    async def test_both_room_modes_send_the_final_order_and_keep_it_on_reconnect(self):
        for mode in ("klasik", "zarta"):
            with self.subTest(mode=mode):
                rooms = RoomManager()
                room = Room("KEDI", 1, None, None, 1, mode=mode)
                host, guest = AsyncMock(), AsyncMock()
                room.players = {1: Player(1, "Deneme", "🙂", host, score=10),
                                2: Player(2, "Konuk", "😎", guest, score=40),
                                3: Player(3, "Bot", "🤖", score=40, is_bot=True)}
                await rooms.finish(room)
                host_result = host.send_json.await_args.args[0]
                guest_result = guest.send_json.await_args.args[0]
                self.assertEqual(host_result["score"], 10)
                self.assertEqual(guest_result["score"], 40)
                self.assertEqual(host_result["standings"], guest_result["standings"])
                self.assertEqual([(x["uid"], x["points"], x["rank"])
                                  for x in host_result["standings"]],
                                 [(2, 40, 1), (3, 40, 1), (1, 10, 3)])
                room.players[4] = Player(4, "Geç gelen", "🐱")
                resumed = AsyncMock()
                await rooms.send_resume(resumed, room, 1)
                resumed.send_json.assert_awaited_once_with(host_result)


class GameFlows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(config, 'DB_PATH', Path(temp.name) / 'test.db'))
        self.enterContext(patch('bilgi.main.evren.health', new_callable=AsyncMock))
        self.enterContext(patch('bilgi.main.pool.start_worker', new_callable=AsyncMock))
        self.enterContext(patch('bilgi.main.pool.seed_initial', new_callable=AsyncMock))
        self.enterContext(patch.object(manager, 'rooms', {}))
        self.addCleanup(lambda: db.conn().close())
        self.client = self.enterContext(TestClient(app, base_url='https://testserver'))
        for limiter in (auth.pin_fail_client, auth.pin_fail_account, auth.login_client, auth.otp_client):
            limiter.hits.clear()
        self.host = self.login('Deneme')

    def login(self, name):
        return self.client.post('/api/auth/username', json={'username': name}).json()['token']

    def test_daily_choices(self):
        self.enterContext(patch.object(config, 'QUIZ_LEN', 10))
        for i in range(10):
            db.conn().execute(
                "INSERT INTO questions(category,difficulty,question,options,correct_index,"
                "norm_hash,created_at) VALUES(?,?,?,?,?,?,?)",
                ('genel-kultur', 'kolay', str(i), db.jdump(['A','B','C','D']), 0, str(i), db.now()))
        db.conn().commit()
        with patch('secrets.token_urlsafe', return_value='daily-test'):
            data = self.client.post('/api/daily/start').json()
        gid = data['game_id']
        self.assertEqual(self.client.post('/api/daily/start').json()['game_id'], gid)
        for _ in range(10):
            q = data['question']
            data = self.client.post('/api/quiz/answer', json={
                'game_id': gid, 'question_id': q['id'], 'choice': q['options'].index('A')
            }).json()
            self.assertTrue(data['correct'])
        self.assertEqual(data['summary']['correct'], 10)
        self.assertEqual(self.client.post('/api/daily/start').status_code, 409)

    def test_logout(self):
        self.assertEqual(self.client.get('/api/me').status_code, 200)
        self.client.post('/api/auth/logout').raise_for_status()
        self.assertEqual(self.client.get('/api/me').status_code, 401)

    def test_invites(self):
        guest = self.login('Konuk')
        for code in ('KELEBEK', 'KARINCA99'):
            with patch.object(manager, '_new_code', return_value=code):
                self.client.post('/api/room/create', json={},
                                 headers={'Authorization': 'Bearer ' + self.host}).raise_for_status()
            url = '/ws/room/' + code + '?token='
            with self.client.websocket_connect(url + self.host) as host:
                self.assertEqual(host.receive_json()['code'], code)
                with self.client.websocket_connect(url + guest) as visitor:
                    self.assertEqual(visitor.receive_json()['code'], code)
                    self.assertEqual(len(host.receive_json()['players']), 2)

    def test_ws_auth_message(self):
        """Jeton URL'de değil, ilk mesajda gelir (erişim kayıtlarına düşmez)."""
        with patch.object(manager, '_new_code', return_value='TEPSI'):
            self.client.post('/api/room/create', json={},
                             headers={'Authorization': 'Bearer ' + self.host}).raise_for_status()
        self.client.cookies.clear()
        with self.client.websocket_connect('/ws/room/TEPSI') as ws:
            ws.send_json({'type': 'auth', 'token': self.host})
            self.assertEqual(ws.receive_json()['code'], 'TEPSI')
        with self.assertRaises(WebSocketDisconnect) as error:
            with self.client.websocket_connect('/ws/room/TEPSI') as ws:
                ws.send_json({'type': 'auth', 'token': 'bozuk'})
                ws.receive_json()
        self.assertEqual(error.exception.code, 4001)

    def test_missing_room(self):
        with self.assertRaises(WebSocketDisconnect) as error:
            with self.client.websocket_connect('/ws/room/YOKTUR?token=' + self.host) as ws:
                ws.receive_json()
        self.assertEqual(error.exception.code, 4004)

    def test_numbered_fallback(self):
        rooms = RoomManager()
        rooms.rooms = dict.fromkeys(wordcodes.WORDS)
        self.assertRegex(rooms._new_code(), r'^[A-Z]{4,8}[0-9]{1,2}$')

    def test_pin_survives_session_key_rotation(self):
        payload = {'username': 'Korumali', 'pin': '0842'}
        url = '/api/auth/username'
        self.client.post(url, json=payload).raise_for_status()
        with patch.object(config, 'SECRET', 'new-test-only'):
            self.client.post(url, json=payload).raise_for_status()
            self.assertFalse(self.client.post(url, json={**payload, 'pin':'1234'}).json()['ok'])

    def test_operator_pin_recovery_preserves_existing_account(self):
        url = '/api/auth/username'
        def login(name, pin):
            return self.client.post(url, json={'username': name, 'pin': pin}).json()
        before = login('Test Oyuncu', '0157')
        self.assertTrue(before['ok'])
        self.assertFalse(asyncio.run(reset_pin.reset_pin('Olmayan', '2468')))
        with self.assertRaises(ValueError):
            asyncio.run(reset_pin.reset_pin('Test Oyuncu', ''))
        self.assertTrue(login('Test Oyuncu', '0157')['ok'])
        self.assertTrue(asyncio.run(reset_pin.reset_pin('test  oyuncu', '2468')))
        self.assertFalse(login('Test Oyuncu', '0157')['ok'])
        after = login('Test Oyuncu', '2468')
        self.assertTrue(after['ok'])
        self.assertEqual(after['user'], before['user'])

    def test_mobile_origins(self):
        for origin in ['capacitor://localhost', 'https://localhost']:
            response = self.client.options('/api/me', headers={
                'Origin': origin, 'Access-Control-Request-Method': 'GET',
                'Access-Control-Request-Headers': 'authorization'})
            self.assertEqual(response.headers['access-control-allow-origin'], origin)

    def test_room_categories(self):
        for mode in ['klasik','zarta']:
            with patch.object(config, 'ROOM_NSFW', False):
                response = self.client.post('/api/room/create', json={'mode':mode, 'category':'argo'})
                self.assertEqual(response.status_code, 400)
                self.assertFalse(self.client.get('/api/categories').json()['room_nsfw'])
            with patch.object(config, 'ROOM_NSFW', True):
                response = self.client.post('/api/room/create', json={'mode':mode, 'category':'argo'})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()['ok'])

    def test_separate_entry_points(self):
        with patch.object(config, 'AUTH_MODE', 'email'):
            self.assertEqual(self.client.post('/api/auth/username', json={'username':'Test'}).status_code, 403)
        self.assertEqual(self.client.post('/api/quiz/start', json={'mode':'gunluk'}).status_code, 422)

    def test_next_timer_and_late_answer(self):
        for i in range(5):
            db.conn().execute(
                "INSERT INTO questions(category,difficulty,question,options,correct_index,"
                "norm_hash,created_at) VALUES(?,?,?,?,?,?,?)",
                ('bilim','kolay',str(i),db.jdump(['A','B','C','D']),0,str(i),db.now()))
        db.conn().commit()
        game = self.client.post('/api/quiz/start', json={'count':5}).json()
        gid = game['game_id']
        def answer(q):
            return self.client.post('/api/quiz/answer', json={
                'game_id':gid,'question_id':q['id'],'choice':q['options'].index('A'),
                'defer_next':True}).json()
        first = answer(game['question'])
        self.assertTrue(first['correct'])
        self.assertNotIn('question', first)
        for _ in range(2):
            self.client.post('/api/quiz/flag', json={'question_id':game['question']['id']}).raise_for_status()
        self.assertEqual(db.conn().execute('SELECT SUM(flags) FROM questions').fetchone()[0], 1)
        self.assertIsNone(db.conn().execute('SELECT issued_at FROM games').fetchone()[0])
        def next_question():
            return self.client.post('/api/quiz/next', json={'game_id':gid,'index':1}).json()['question']
        q = next_question()
        self.assertEqual(q['seconds'], config.question_seconds('kolay'))
        with patch.object(db, 'now', return_value=db.now()+q["seconds"]+1):
            self.assertEqual(next_question()['seconds'], 0)
            self.assertFalse(answer(q)['correct'])


    def test_category_leaderboards(self):
        uid = self.client.get('/api/me').json()['id']
        games = [
            ('solo', 'bilim', 100, 1, 0),
            ('adaptif', 'bilim', 40, 1, 9),
            ('solo', 'bilim', 300, 0, 0),
            ('solo', 'spor', 70, 1, 0),
            ('solo', None, 50, 1, 0),
            ('adaptif', 'karisik', 20, 1, 0),
            ('gunluk', None, 800, 1, 0),
            ('klasik', 'bilim', 1200, 1, 0),
        ]
        for i, (mode, cat, score, finished, age) in enumerate(games):
            db.conn().execute(
                "INSERT INTO games(id,user_id,mode,category,question_ids,score,finished,created_at) "
                "VALUES(?,?,?,?,'[1]',?,?,?)",
                (str(i), uid, mode, cat, score, finished, db.now()-age*86400))
        db.conn().commit()

        def points(category, scope='all'):
            r = self.client.get('/api/leaderboard', params={'category':category, 'scope':scope})
            r.raise_for_status()
            return [row['points'] for row in r.json()['leaderboard']]

        self.assertEqual(points('bilim'), [140])
        self.assertEqual(points('bilim', 'week'), [100])
        self.assertEqual(points('spor'), [70])
        self.assertEqual(points('karisik'), [70])
        self.assertEqual(points('tarih'), [])
        self.assertEqual(self.client.get('/api/leaderboard?category=yok').status_code, 400)

    def test_wrong_pins_are_limited_per_client(self):
        url = '/api/auth/username'
        self.client.post(url, json={'username': 'Kilitli', 'pin': '4321'}).raise_for_status()
        def attempt(pin, ip):
            return self.client.post(url, json={'username': 'Kilitli', 'pin': pin},
                                    headers={'CF-Connecting-IP': ip}).json()
        for _ in range(5):
            self.assertEqual(attempt('0000', '1.1.1.1')['error'], 'PIN hatalı.')
        self.assertEqual(attempt('4321', '1.1.1.1')['error'], auth.TOO_MANY)
        self.assertTrue(attempt('4321', '2.2.2.2')['ok'])

    def test_only_the_creating_session_can_claim_a_pinless_name(self):
        url = '/api/auth/username'
        self.assertFalse(self.client.post(url, json={'username': 'deneme', 'pin': '1111'}).json()['ok'])
        visitor = {'Authorization': 'Bearer ' + self.login('Deneme')}
        owner = {'Authorization': 'Bearer ' + self.host}
        self.assertFalse(self.client.get('/api/me', headers=visitor).json()['can_set_pin'])
        self.assertEqual(self.client.post('/api/me/pin', json={'pin': '1111'}, headers=visitor).status_code, 400)
        self.assertTrue(self.client.get('/api/me', headers=owner).json()['can_set_pin'])
        self.client.post('/api/me/pin', json={'pin': '2222'}, headers=owner).raise_for_status()
        self.assertEqual(self.client.post('/api/me/pin', json={'pin': '3333'}, headers=owner).status_code, 400)
        self.assertTrue(self.client.post(url, json={'username': 'Deneme', 'pin': '2222'}).json()['ok'])

    def test_turkish_capital_i_is_the_same_account(self):
        ids = {self.client.post('/api/auth/username', json={'username': n}).json()['user']['id']
               for n in ('İrem', 'irem', 'IREM')}
        self.assertEqual(len(ids), 1)

    def test_email_codes_are_closed_in_username_mode(self):
        with patch('bilgi.auth._send_email') as send:
            self.assertEqual(self.client.post('/api/auth/request', json={'email': 'a@b.co'}).status_code, 403)
            self.assertEqual(self.client.post('/api/auth/verify', json={'email': 'a@b.co', 'code': '1'}).status_code, 403)
            send.assert_not_called()

    def test_other_profiles_hide_the_login_name(self):
        me = self.client.get('/api/me').json()
        self.assertIn('email', me)
        other = self.client.get(f"/api/profile/{me['id']}").json()
        self.assertNotIn('email', other)
        self.assertNotIn('has_pin', other)
        self.assertEqual(self.client.get('/api/profile/99999').status_code, 404)

    def test_docs_closed_and_headers_present(self):
        self.assertEqual(self.client.get('/docs').status_code, 404)
        self.assertEqual(self.client.get('/healthz').headers['x-content-type-options'], 'nosniff')
        self.assertEqual(self.client.get('/icons/apple-touch-icon.png').status_code, 200)


class Rooms(unittest.IsolatedAsyncioTestCase):
    async def test_vote_ids_do_not_reveal_the_answer(self):
        question = {'id': 1, 'category': 'bilim', 'question': 'Soru?', 'answer': 'gerçek', 'fakes': '[]'}
        seen = set()
        for _ in range(40):
            rooms = RoomManager()
            room = Room('KEDI', 1, None, None, 1, mode='zarta', state='playing')
            room.players = {i: Player(i, str(i), '🙂', AsyncMock()) for i in (1, 2, 3)}
            def fill(*_):
                for p in room.players.values():
                    p.fake = f'blöf {"abc"[p.uid - 1]}'
            with patch('bilgi.rooms.asyncio.sleep', new_callable=AsyncMock), \
                 patch('bilgi.rooms.pool.zarta_pick', new_callable=AsyncMock, return_value=[question]), \
                 patch('bilgi.rooms.pool.zarta_bump', new_callable=AsyncMock), \
                 patch.object(config, 'ZARTA_VOTE_SECONDS', 0), \
                 patch.object(rooms, '_take_pin', return_value=None), \
                 patch.object(rooms, '_schedule_bot_fakes', side_effect=fill):
                await rooms._run_zarta(room)
            self.assertEqual([o['id'] for o in room.z_options], [0, 1, 2, 3])
            self.assertEqual(room.z_options[room.z_real_oid]['text'], 'gerçek')
            for oid, uids in room.z_owners.items():
                self.assertEqual(room.z_options[oid]['text'], room.players[uids[0]].fake)
            seen.add(room.z_real_oid)
        self.assertGreater(len(seen), 1)

    async def test_rooms_with_only_bots_are_removed(self):
        rooms = RoomManager()
        room = rooms.create(1, None, None, 1)
        room.players = {1: Player(1, 'A', '🙂', connected=False)}
        rooms.add_bot(room)
        rooms.cleanup()
        room.empty_since -= 1000
        rooms.cleanup()
        self.assertNotIn(room.code, rooms.rooms)

    async def test_host_is_handed_over_after_leaving(self):
        rooms = RoomManager()
        rooms.HOST_GRACE = 0
        room = Room('KEDI', 1, None, None, 1)
        room.players = {1: Player(1, 'A', '🙂', connected=False), -1: Player(-1, 'B', '🤖', is_bot=True),
                        2: Player(2, 'C', '🙂', AsyncMock())}
        rooms.watch_host(room)
        await room.host_task
        self.assertEqual(room.host_uid, 2)

    async def test_failed_round_returns_to_the_lobby(self):
        rooms = RoomManager()
        room = Room('KEDI', 1, None, None, 1, state='playing', qids=[1])
        room.players = {1: Player(1, 'A', '🙂', AsyncMock())}
        with patch('bilgi.rooms.asyncio.sleep', new_callable=AsyncMock), \
             patch('bilgi.rooms.db.query_one', side_effect=RuntimeError), self.assertLogs('bilgi.rooms'):
            await rooms._run(room)
        self.assertEqual(room.state, 'lobby')

    async def test_player_joining_during_a_broadcast(self):
        rooms = RoomManager()
        room = Room('KEDI', 1, None, None, 1)
        async def join(_):
            room.players[2] = Player(2, 'B', '🙂')
        room.players = {1: Player(1, 'A', '🙂', AsyncMock(send_text=join))}
        await rooms.broadcast(room, {})
        self.assertTrue(room.players[1].connected)


class Hashes(unittest.TestCase):
    def test_signs_separate_questions_but_hyphens_do_not(self):
        self.assertNotEqual(pool._hash('8 + 2 kaçtır?'), pool._hash('8 - 2 kaçtır?'))
        self.assertEqual(pool._hash('E-posta nedir?'), pool._hash('Eposta nedir'))


class Timing(unittest.TestCase):
    def test_speed_bonus_scales_with_question(self):
        with patch.object(config, 'QUESTION_SECONDS', 30):
            for difficulty, limit in [('kolay', 15), ('orta', 20), ('zor', 30)]:
                self.assertEqual(config.question_seconds(difficulty), limit)
                score = game.score_answer(True, limit / 2, difficulty, 1)
                self.assertEqual(score['speed'], score['base'])
                self.assertEqual(game.score_answer(True, limit, difficulty, 1)['speed'], 0)
        with patch.object(config, 'QUESTION_SECONDS', 5):
            self.assertEqual(config.question_seconds('zor'), 5)

    def test_bot_delay_is_bounded(self):
        with patch('bilgi.rooms.random.uniform', side_effect=lambda low, high: high):
            for limit in (3, 4, 5):
                self.assertEqual(bot_delay(30, limit), limit)
                self.assertLess(bot_delay(1, limit), 1)
