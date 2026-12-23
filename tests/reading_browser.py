"""Disposable AgentHub QA only. Exercise rendering, thread controls and private knowledge in Playwright Chromium."""
from contextlib import ExitStack
from playwright.sync_api import expect,sync_playwright
from admin_agents_api import qa_origin
from browser_smoke import button,assert_width
from collaboration_api import Fixture,key

CODE="def test():\n    return '"+("x"*180)+"'"
BODY="""**历史消息** [危险链接](javascript:alert%281%29)

<img src=x onerror=alert(1)>

| 项目 | 结果 |
| --- | --- |
| A | """+"y"*190+" |\n\n```python\n"+CODE


def verify(page):
    rich=page.locator(".feed .rich")
    expect(rich.locator("strong")).to_have_text("历史消息")
    expect(rich.locator("a,img,script")).to_have_count(0)
    expect(rich.locator("tbody td")).to_have_count(2)
    expect(rich.locator(".hljs-keyword").first).to_be_visible()
    expect(rich.locator("pre code")).to_have_text(CODE)
    for width in (320,390,768,920,1360):
        page.set_viewport_size({"width":width,"height":844})
        assert_width(page)
        for selector in (".tableScroll","pre"):
            assert rich.locator(selector).evaluate("el=>el.scrollWidth>el.clientWidth && ['auto','scroll'].includes(getComputedStyle(el).overflowX)"),(width,selector)
    for action,expected in (("复制代码",CODE),("复制原文",BODY)):
        if action=="复制原文":
            button(page,"消息操作")
        button(page,action)
        expect(page.get_by_role("button",name="已复制").last).to_be_visible()
        assert page.evaluate("navigator.clipboard.readText()").replace("\r\n","\n")==expected
    button(page,"关闭")
    print("PASS safe GFM, open fence, highlight, clipboard and five widths",flush=True)


def run():
    with ExitStack() as stack,sync_playwright() as pw:
        site=qa_origin()
        f=Fixture(stack,site)
        f.x.write("/agent/messages",body=BODY,client_id=key())
        browser=pw.chromium.launch()
        page=browser.new_page(viewport={"width":1360,"height":844})
        # Capture the exact payload without touching the operator's clipboard.
        page.add_init_script("""let copied = '';
            Object.defineProperty(navigator, 'clipboard', {value: {
                writeText: async text => { copied=text }, readText: async () => copied
            }});""")
        page.context.add_cookies([dict(name=k,value=v,url=site) for k,v in f.a.cookies.items()])
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.set_default_timeout(10000)
        page.goto(site,wait_until="networkidle")
        if page.locator("dialog.noticePanel[open]").count():
            button(page,"我知道了")
        agent=page.get_by_text("助手甲",exact=True).first
        agent.click()
        verify(page)
        page.set_viewport_size({"width":320,"height":844})
        dialogs=iter(("原名","修改后的会话","价格"))
        page.on("dialog",lambda d:d.accept(next(dialogs)))
        button(page,"新会话")
        expect(page.locator(".feed .rich")).to_have_count(0)
        button(page,"重命名")
        expect(page.locator(".threadBar option:checked")).to_have_text("修改后的会话")
        assert_width(page)
        page.locator(".messageTools input[type=file]").set_input_files(dict(
            name="交接记录.txt",mimeType="text/plain",buffer="文件预览验收".encode()))
        button(page,"预览")
        expect(page.locator("dialog[open] pre")).to_have_text("文件预览验收")
        button(page,"导入知识库")
        page.locator(".library .entry").filter(has_text="交接记录.txt").click()
        expect(page.locator(".library .rich")).to_contain_text("文件预览验收")
        expect(page.get_by_text("仅自己可见",exact=True)).to_be_visible()
        assert not f.b.read("/library")
        assert_width(page)
        button(page,"返回列表")
        button(page,"＋提示词")
        page.locator(".library").get_by_label("标题").fill("变量测试")
        page.get_by_label("分类与标签").fill("问答")
        page.locator(".library textarea").fill("请比较{{主题}}")
        page.locator(".library .primary").click()
        expect(page.locator(".library .entry").filter(has_text="变量测试")).to_be_visible()
        button(page,"返回")
        agent.click()
        button(page,"表情和快捷回复")
        button(page,"问答 · 变量测试")
        expect(page.get_by_placeholder("输入消息…")).to_have_value("请比较价格")
        assert_width(page)
        assert not errors,errors
        print("PASS rename, thread isolation, preview, knowledge import, private scope and prompt variables",flush=True)
        page.close()
        browser.close()


if __name__=="__main__":
    run()
