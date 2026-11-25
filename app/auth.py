import asyncio
import os

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from .common import (
    SESSION_PATH,
    ensure_dirs,
    get_credentials,
    get_proxy,
    load_config,
    proxy_description,
)


async def main():
    ensure_dirs()
    cfg = load_config()
    api_id, api_hash = get_credentials()
    proxy = get_proxy(cfg)

    print("=" * 60)
    print("TG Gallery Collector - Telegram 登录助手")
    print("=" * 60)
    print("代理：%s" % proxy_description(cfg))

    phone = os.getenv("TG_AUTH_PHONE", "").strip()
    code = os.getenv("TG_AUTH_CODE", "").strip()
    password_2fa = os.getenv("TG_AUTH_2FA", "").strip()

    client = TelegramClient(SESSION_PATH, api_id, api_hash, proxy=proxy)

    try:
        if phone:
            print("\n正在用手机号登录：%s" % phone)
            await client.connect()
            if not await client.is_user_authorized():
                if code:
                    print("正在提交验证码：%s ..." % phone)
                    sent = await client.send_code_request(phone)
                    try:
                        await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
                    except SessionPasswordNeededError:
                        if password_2fa:
                            await client.sign_in(password=password_2fa)
                        else:
                            raise RuntimeError("该账号已开启两步验证，请设置 TG_AUTH_2FA 后重试")
                else:
                    sent = await client.send_code_request(phone)
                    print("验证码已发送至 %s" % phone)
                    print("phone_code_hash: %s" % sent.phone_code_hash)
                    print("设置验证码的方式：docker compose run --rm -e TG_AUTH_CODE=<code> tgcollector python -m app.auth")
                    return
        else:
            print("\n未设置 TG_AUTH_PHONE，进入交互登录；手机号格式如 +86xxxxxxxxxxx\n")
            await client.start()

        me = await client.get_me()
        print("\n" + "=" * 60)
        print("Telegram 登录成功")
        print("昵称：%s" % getattr(me, "first_name", ""))
        print("用户名：@%s" % (getattr(me, "username", "") or "?"))
        print("Session：%s.session" % SESSION_PATH)
        print("=" * 60)

    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
