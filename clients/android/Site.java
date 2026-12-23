package app.agenthub.workspace;

import java.net.URI;
import java.util.Locale;

final class Site {
    static final String DEFAULT_ORIGIN = "";
    static final String UPDATE_ROOT = "";

    static String update(String platform, Object code, int installed) {
        if (!"android".equals(platform)) throw new IllegalArgumentException();
        if (code == null) return null;
        if (!(code instanceof Integer) || (Integer)code <= 0) throw new IllegalArgumentException();
        return (Integer)code > installed ? UPDATE_ROOT + "AgentHub-" + code + ".apk" : null;
    }

    static String origin(String input) {
        URI uri = URI.create(input.trim());
        if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null ||
                uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null ||
                (!uri.getPath().isEmpty() && !uri.getPath().equals("/")) ||
                uri.getPort() == 0 || uri.getPort() > 65535)
            throw new IllegalArgumentException();
        int port = uri.getPort();
        return "https://" + uri.getHost().toLowerCase(Locale.ROOT)
                + (port == -1 || port == 443 ? "" : ":" + port);
    }

    static boolean isAttachment(String endpoint, String url) {
        if (url == null || !url.startsWith(endpoint + "/api/v1/files/")) return false;
        return url.substring(endpoint.length()).matches("/api/v1/files/[a-f0-9]{32}");
    }

    static String sessionCookie(String cookies) {
        if (cookies != null) {
            for (String part : cookies.split(";")) {
                String candidate = part.trim();
                if (candidate.matches("agenthub_session=[A-Za-z0-9_-]+")) return candidate;
            }
        }
        return null;
    }

    static String nativeAction(String endpoint, String url, boolean mainFrame, boolean gesture) {
        if (!mainFrame || !gesture) return null;
        if (url.equals(endpoint + "/_agenthub/switch")) return "switch";
        if (url.equals(endpoint + "/_agenthub/update")) return "update";
        return null;
    }

    static boolean allows(String endpoint, String input) {
        try {
            URI uri = URI.create(input);
            String path = uri.normalize().getPath().toLowerCase(Locale.ROOT).replaceFirst("^/+", "");
            return origin(uri.getScheme() + "://" + uri.getRawAuthority()).equals(endpoint)
                    && !path.startsWith("admin") && !path.startsWith("api/v1/admin")
                    && !path.contains("..") && !path.contains("\\");
        } catch (RuntimeException badAddress) {
            return false;
        }
    }
}
