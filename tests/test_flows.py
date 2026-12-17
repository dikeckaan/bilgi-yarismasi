"""Run with python -m unittest discover -s tests."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bilgi import config, db, wordcodes
from bilgi.main import app, manager
from bilgi.rooms import RoomManager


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

    def test_missing_room(self):
        with self.assertRaises(WebSocketDisconnect) as error:
            with self.client.websocket_connect('/ws/room/YOKTUR?token=' + self.host) as ws:
                ws.receive_json()
        self.assertEqual(error.exception.code, 4004)

    def test_numbered_fallback(self):
        rooms = RoomManager()
        rooms.rooms = dict.fromkeys(wordcodes.WORDS)
        self.assertRegex(rooms._new_code(), r'^[A-Z]{4,8}[0-9]{1,2}$')
