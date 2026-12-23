package app.agenthub.workspace;

public final class SiteTest {
    public static void main(String[] args) {
        if (Site.update("android", null, 4) != null || Site.update("android", 3, 4) != null
                || Site.update("android", 4, 4) != null
                || !(Site.UPDATE_ROOT + "AgentHub-5.apk").equals(Site.update("android", 5, 4)))
            throw new AssertionError("Version checks");
        for (Object bad : new Object[]{"5", 0, -1, 4.5, "https://other.example", 2147483648L}) {
            try { Site.update("android", bad, 4); throw new AssertionError(); }
            catch (IllegalArgumentException expected) { }
        }
        try { Site.update("windows", 5, 4); throw new AssertionError(); }
        catch (IllegalArgumentException expected) { }
        String site = Site.origin("https://EXAMPLE.org:443/");
        if (!site.equals("https://example.org") || !Site.allows(site, site + "/api/v1/me")) {
            throw new AssertionError();
        }
        String[] forbidden = {"https://example.org:8443/", "https://other.example/",
            "http://example.org/", "https://example.org/admin", site + "/%61dmin",
            site + "/api/v1/admin/users", "file:///etc", "javascript:foo", "https://bad@example.org/"};
        for (String target : forbidden) {
            if (Site.allows(site, target)) throw new AssertionError(target);
        }
        for (String action : new String[]{"switch","update"}) {
            String link = site + "/_agenthub/" + action;
            if (!action.equals(Site.nativeAction(site, link, true, true))
                    || Site.nativeAction(site, link, false, true) != null
                    || Site.nativeAction(site, link, true, false) != null
                    || Site.nativeAction(site, link + "?site=x", true, true) != null
                    || Site.nativeAction("https://other.example", link, true, true) != null)
                throw new AssertionError("Native action restrictions");
        }
        String file = site + "/api/v1/files/0123456789abcdef0123456789abcdef";
        if (!Site.isAttachment(site, file)) throw new AssertionError();
        for (String invalid : new String[]{file + "?next=x", file + "#secret", file + "/",
                file.replace(site, "https://other.example.org"), file.replace(site, site + ":8080"),
                file.replace("files/", "files/%2f"), file.substring(0, file.length() - 1),
                file.replace("files/", "agent/files/"), file.replace(site, site + "@evil.example")}) {
            if (Site.isAttachment(site, invalid)) throw new AssertionError(invalid);
        }
        if (!"agenthub_session=demo".equals(Site.sessionCookie("other=x; agenthub_session=demo; extra=y"))
                || Site.sessionCookie("other=demo") != null
                || Site.sessionCookie("agenthub_session=demo\r\nHeader: bad") != null)
            throw new AssertionError("Cookie isolation");
        System.out.println("Origin, attachment URL and session isolation checks passed");
    }
}
