"""Smoke all independent operator screens in both viewport sizes on the QA pair."""
from playwright.sync_api import sync_playwright, expect
from admin_agents_api import admin_origin, operator, qa_origin
from browser_smoke import assert_width
from collaboration_api import Client

PAGES = ("dashboard users agents requests tasks groups reports rules review appeals audit "
         "security notifications storage monitor settings").split()


def run():
    qa_origin()
    origin = admin_origin()
    with Client(base_url=origin+"/api/v1",headers={"Origin":origin},trust_env=False) as admin, sync_playwright() as p:
        admin.write("/login",**operator())
        browser=p.chromium.launch(channel="chrome")
        tab=browser.new_page()
        tab.context.add_cookies([dict(name=k,value=v,url=origin) for k,v in admin.cookies.items()])
        errors=[]
        tab.on("pageerror",lambda exc:errors.append(str(exc)))
        tab.on("response",lambda r:errors.append((r.url,r.status)) if r.status>=400 else None)
        for width in (1360,390):
            tab.set_viewport_size({"width":width,"height":844})
            for name in PAGES:
                tab.goto(origin+"/#"+name,wait_until="networkidle",timeout=30000)
                expect(tab.locator("#screen")).to_be_visible()
                assert tab.locator("#screen").inner_text().strip(),name
                assert_width(tab)
                assert not errors,(name,errors)
            print("PASS",width,len(PAGES),"operator screens",flush=True)
        browser.close()


if __name__=="__main__":
    run()
