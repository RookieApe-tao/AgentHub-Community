"""Only for the disposable Compose pair. Exercises temporary MFA with a test authenticator."""
from base64 import b64decode
from contextlib import ExitStack
import time
import subprocess

import cv2
import numpy as np
import pyotp
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import assert_width, button
from collaboration_api import Client


def run():
    with ExitStack() as stack:
        site, console = qa_origin(), admin_origin()

        def client(origin):
            return stack.enter_context(Client(base_url=origin+"/api/v1", headers={"Origin":origin},
                                              trust_env=False, timeout=30))

        admin, user, second = client(console), client(site), client(console)
        admin.read("/admin/factor", {401})
        admin.write("/login", **operator())
        second.write("/login", **operator())
        assert admin.read("/admin/factor") == {"enabled":False}
        account = credentials()
        user.write("/register", **account)
        settings = admin.read("/admin/defaults")
        try:
            admin.write("/admin/defaults", **{**settings,"login_limit":2,"failure_alert":2})
            for status in (401,401,429):
                user.write("/login", {status}, id=account["id"], password="wrong-passphrase")
            data = admin.read("/admin/security")
            ip = next(r["source_ip"] for r in data["recent_failures"] if r["account_id"]==account["id"])
            assert ip and any(r["source_ip"]==ip for r in data["suspicious"])
            admin.write("/admin/ip-blocks", {422}, address="not an IP", hours=1, reason="test")
            block = dict(address=ip, reason="QA block", hours=1)
            admin.write("/admin/ip-blocks", **block)
            try:
                user.read("/me", {403})
                user.read("/health")
                admin.write("/admin/ip-blocks", {409}, **block)
                assert admin.read("/admin/ip-blocks")["total"] >= 1
            finally:
                admin.write("/admin/ip-blocks/remove", address=ip, reason="QA unblock")
            user.read("/me")
        finally:
            admin.write("/admin/defaults", **{**settings, "policy_version":admin.read("/admin/defaults")["policy_version"]})
        print("PASS login policy, IP alert, block and unblock, admin isolation",flush=True)

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            tab = browser.new_page(viewport={"width":390,"height":844})
            tab.goto(console+"/#security",wait_until="domcontentloaded",timeout=60000)
            def password_login():
                tab.fill("#loginId",operator()["id"])
                tab.fill("#loginPassword",operator()["password"])
                expect(tab.locator("#loginCode")).to_be_hidden()
                tab.click("#loginSubmit")
            def prepare_factor():
                password_login()
                tab.fill("#factorPassword",operator()["password"])
                button(tab,"绑定验证器")
                qr = tab.locator(".factorSetup img")
                expect(qr).to_be_visible()
                assert_width(tab)
                data_url = qr.get_attribute("src")
                pixels = cv2.imdecode(np.frombuffer(b64decode(data_url.split(",")[1]),np.uint8), cv2.IMREAD_GRAYSCALE)
                uri = cv2.QRCodeDetector().detectAndDecode(pixels)[0]
                assert uri.startswith("otpauth://totp/")
                totp = pyotp.parse_uri(uri)
                recovery = tab.locator("#recoveryCode").inner_text()
                assert len(recovery)==32
                tab.locator(".factorSetup input").check()
                return totp, recovery

            totp, recovery = prepare_factor()
            tab.fill("#factorCode",totp.now())
            try:
                button(tab,"确认启用")
                expect(tab.locator("#loginForm")).to_be_visible()
                second.read("/me",{401})
                subprocess.run(["docker","restart","agenthubqa-admin-console-1"], check=True, stdout=subprocess.DEVNULL)
                for _ in range(30):
                    try:
                        if admin.get("/health").is_success:
                            break
                    except Exception:
                        pass
                    time.sleep(1)
                password_login()
                expect(tab.locator("#loginCode")).to_be_visible()
                admin.write("/login",{401},**operator())
                later = totp.at(time.time()+30)
                admin.write("/login",**operator(),code=later)
                second.write("/login",{401},**operator(),code=later)
                assert admin.read("/admin/factor")=={"enabled":True}
                assert second.write("/login", **operator(),code=recovery)["recovered"]
                admin.read("/me",{401})
                admin.write("/login",{401},**operator(),code=recovery)
                assert second.read("/admin/factor")=={"enabled":False}
                events=second.read("/admin/paged/audit?action=security")["items"]
                assert any(r["action"]=="security:factor:recovered" for r in events)
                assert recovery not in str(events) and totp.secret not in str(events)
                print("PASS authenticator binding, session invalidation, dynamic code, replay denial and one-use recovery")
                tab.reload()
                totp, recovery = prepare_factor()
                now = time.time()
                tab.fill("#factorCode",totp.at(now-30))
                button(tab,"确认启用")
                password_login()
                tab.fill("#loginCode",totp.at(now))
                tab.click("#loginSubmit")
                tab.fill("#factorPassword",operator()["password"])
                tab.fill("#factorCode",totp.at(now+30))
                button(tab,"关闭二次验证")
                password_login()
                expect(tab.locator("#factorPassword")).to_be_visible()
                print("PASS manual disable and password-only login")
            finally:
                # If an assertion failed after activation, leave the test console usable.
                if second.get("/me").status_code==401 or second.read("/admin/factor")["enabled"]:
                    second.post("/login",json={**operator(),"code":recovery})
                browser.close()


if __name__ == "__main__":
    run()
