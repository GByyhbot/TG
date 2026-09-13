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
    print("TG Gallery Collector - Telegram ????")
    print("=" * 60)
    print("???%s" % proxy_description(cfg))

    phone = os.getenv("TG_AUTH_PHONE", "").strip()
    code = os.getenv("TG_AUTH_CODE", "").strip()
    password_2fa = os.getenv("TG_AUTH_2FA", "").strip()

    client = TelegramClient(SESSION_PATH, api_id, api_hash, proxy=proxy)

    try:
        if phone:
            print("\n????????? %s" % phone)
            await client.connect()
            if not await client.is_user_authorized():
                if code:
                    print("???? %s ..." % phone)
                    sent = await client.send_code_request(phone)
                    try:
                        await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
                    except SessionPasswordNeededError:
                        if password_2fa:
                            await client.sign_in(password=password_2fa)
                        else:
                            raise RuntimeError("???????????? TG_AUTH_2FA ????")
                else:
                    sent = await client.send_code_request(phone)
                    print("??????? %s" % phone)
                    print("phone_code_hash: %s" % sent.phone_code_hash)
                    print("?? TG_AUTH_CODE ???: docker compose run --rm -e TG_AUTH_CODE=<code> tgcollector python -m app.auth")
                    return
        else:
            print("\n???????????? +86xxxxxxxxxxx\n")
            await client.start()

        me = await client.get_me()
        print("\n" + "=" * 60)
        print("Telegram ????")
        print("???%s" % getattr(me, "first_name", ""))
        print("????@%s" % (getattr(me, "username", "") or "?"))
        print("Session?%s.session" % SESSION_PATH)
        print("=" * 60)

    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
