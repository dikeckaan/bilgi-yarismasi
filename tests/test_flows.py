"""Run with python -m unittest discover -s tests."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bilgi import config, db, game, reset_pin, wordcodes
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
