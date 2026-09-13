import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app import webapi


class LoginLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.sessions = Path(self.temp.name)
        self.patches = [patch.object(webapi, 'SESSIONS_DIR', self.sessions),
                        patch.object(webapi, '_LOGIN_STATES', {})]
        for item in self.patches:
            item.start()

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def add_login(self, key, age=0, kind='phone'):
        client = Mock()
        client.disconnect = AsyncMock()
        webapi._LOGIN_STATES[key] = {
            'client': client, 'created_at': time.time() - age, 'type': kind,
        }
        (self.sessions / f'login_{key}.session').write_bytes(b'temporary')
        return client

    async def test_expiration_removes_only_expired_temporary_sessions(self):
        old, fresh = 'a' * 32, 'b' * 32
        expired = self.add_login(old, webapi._LOGIN_TTL + 1)
        active = self.add_login(fresh)
        collector = self.sessions / 'tgcollector.session'
        collector.write_bytes(b'collector')
        await webapi._expire_logins()
        expired.disconnect.assert_awaited_once()
        expired.session.close.assert_called_once()
        active.disconnect.assert_not_awaited()
        self.assertNotIn(old, webapi._LOGIN_STATES)
        self.assertIn(fresh, webapi._LOGIN_STATES)
        self.assertFalse((self.sessions / f'login_{old}.session').exists())
        self.assertEqual(collector.read_bytes(), b'collector')

    async def test_cancel_is_idempotent_and_disconnects(self):
        key = 'c' * 32
        client = self.add_login(key)
        await webapi.tg_login_cancel(key)
        await webapi.tg_login_cancel(key)
        client.disconnect.assert_awaited_once()
        self.assertFalse(webapi._LOGIN_STATES)

    async def test_qr_poll_rejects_phone_session(self):
        key = 'd' * 32
        self.add_login(key)
        with self.assertRaises(webapi.HTTPException) as error:
            await webapi.tg_login_qr_status(key)
        self.assertEqual(error.exception.status_code, 400)

    async def test_shutdown_closes_active_logins(self):
        client = self.add_login('e' * 32)
        async with webapi._lifespan(webapi.web_app):
            pass
        client.disconnect.assert_awaited_once()
        self.assertFalse(webapi._LOGIN_STATES)

    async def test_two_factor_prompt_and_password_sign_in(self):
        key = 'f' * 32
        client = self.add_login(key)
        webapi._LOGIN_STATES[key].update(phone='+12345', phone_code_hash='hash')
        client.connect = AsyncMock()
        client.sign_in = AsyncMock(side_effect=webapi.SessionPasswordNeededError(None))
        with self.assertRaises(webapi.HTTPException) as error:
            await webapi.tg_login_verify(key, '12345', '')
        self.assertEqual(error.exception.status_code, 401)
        self.assertIn('两步验证密码', error.exception.detail)
        client.sign_in = AsyncMock(side_effect=[webapi.SessionPasswordNeededError(None), None])
        with patch.object(webapi.StringSession, 'save', return_value='session'), \
                patch.object(webapi, '_apply_session_to_collector', new=AsyncMock(return_value=True)):
            response = await webapi.tg_login_verify(key, '12345', 'secret')
        self.assertEqual(response.status_code, 200)
        client.sign_in.assert_awaited_with(password='secret')

    async def test_cleanup_preserves_session_when_application_failed(self):
        key = 'a1' * 16
        self.add_login(key)
        await webapi._cleanup_login(key, remove_files=False)
        self.assertTrue((self.sessions / f'login_{key}.session').exists())
