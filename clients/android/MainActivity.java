package app.agenthub.workspace;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import java.io.OutputStream;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.InputMethodManager;
import android.webkit.*;
import android.widget.*;
import org.json.JSONObject;
import javax.net.ssl.HttpsURLConnection;
import java.net.URL;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private LinearLayout root;
    private LinearLayout bar;
    private boolean updating, backPending;
    private EditText address;
    private TextView status;
    private Button connect;
    private WebView web;
    private static final int UPLOAD = 101, SAVE = 102;
    private ValueCallback<Uri[]> selection;
    private String pendingFile;
    private String activeSite;

    private int dp(int size) {
        return Math.round(size * getResources().getDisplayMetrics().density);
    }

    private TextView label(String value, int size) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(0xff243d47);
        view.setGravity(Gravity.CENTER);
        return view;
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        setContentView(root);
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
        bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(12), dp(6), dp(12), dp(6));
        address = new EditText(this);
        address.setHint("HTTPS 用户站地址");
        address.setTextSize(14);
        address.setSingleLine();
        address.setSaveEnabled(false);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setText(getPreferences(0).getString("origin", Site.DEFAULT_ORIGIN));
        connect = new Button(this);
        connect.setText("连接");
        connect.setBackgroundColor(0xff008974);
        connect.setTextColor(Color.WHITE);
        connect.setOnClickListener(v -> verify());
        bar.addView(address, new LinearLayout.LayoutParams(0, dp(48), 1));
        bar.addView(connect, dp(70), dp(42));
        root.addView(bar, -1, -2);
        status = label("AgentHub\n\n请输入可信的 HTTPS 用户站根地址\n不支持管理后台或 HTTP 地址", 16);
        status.setTypeface(Typeface.DEFAULT_BOLD);
        status.setLineSpacing(dp(5), 1);
        root.addView(status, new LinearLayout.LayoutParams(-1, 0, 1));
        if (address.length() > 0) verify();
    }

    private void removeBrowser() {
        if (web == null) return;
        activeSite = pendingFile = null;
        finishSelection(null);
        root.removeView(web);
        web.stopLoading();
        web.destroy();
        web = null;
    }

    private void verify() {
        removeBrowser();
        status.setVisibility(View.VISIBLE);
        String endpoint;
        try {
            endpoint = Site.origin(address.getText().toString());
        } catch (RuntimeException invalid) {
            bar.setVisibility(View.VISIBLE);
            status.setText("请输入可信 HTTPS 根地址\n不要包含账号、密码或路径。");
            return;
        }
        ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE))
                .hideSoftInputFromWindow(address.getWindowToken(), 0);
        address.clearFocus();
        bar.setVisibility(View.GONE);
        address.setEnabled(false);
        connect.setEnabled(false);
        status.setText("正在验证用户站…");
        worker.execute(() -> {
            boolean valid = isUserSite(endpoint);
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing()) return;
                address.setEnabled(true);
                connect.setEnabled(true);
                if (!valid) {
                    bar.setVisibility(View.VISIBLE);
                    status.setText("无法验证用户站\n请检查地址、HTTPS 证书和网络。");
                    return;
                }
                address.setText(endpoint);
                getPreferences(0).edit().putString("origin", endpoint).apply();
                showWorkspace(endpoint);
            });
        });
    }

    private void checkUpdates() {
        if (Site.UPDATE_ROOT.isEmpty()) {
            notifyUser("此构建未配置更新源");
            return;
        }
        if (updating) return;
        updating = true;
        worker.execute(() -> {
            try {
                android.content.pm.PackageInfo app = getPackageManager().getPackageInfo(getPackageName(), 0);
                JSONObject release = readJson(Site.UPDATE_ROOT + "android.json");
                Object number = release.get("code");
                String link = Site.update(release.getString("platform"),
                        number == JSONObject.NULL ? null : number, app.versionCode);
                if (link == null) {
                    notifyUser("当前版本 " + app.versionName + "，暂无更高版本的安装包");
                    return;
                }
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    new android.app.AlertDialog.Builder(this)
                        .setTitle("AgentHub 更新")
                        .setMessage("当前版本 " + app.versionName + "，新版本编号 " + number +
                            "。请先保存工作。将用浏览器下载官方安装包，安装失败请保留原应用并稍后重试，不要卸载或清除数据。")
                        .setNegativeButton("稍后", null)
                        .setPositiveButton("打开浏览器", (dialog, which) -> {
                            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(link))); }
                            catch (RuntimeException e) { notifyUser("无法打开浏览器，原应用可继续使用"); }
                        }).show();
                });
            } catch (Exception e) {
                notifyUser("无法检查更新，请核对网络和证书后重试。原应用可继续使用");
            } finally {
                runOnUiThread(() -> { updating = false; });
            }
        });
    }

    private static boolean isUserSite(String endpoint) {
        try { return readJson(endpoint + "/api/v1/site").get("registration_open") instanceof Boolean; }
        catch (Exception e) { return false; }
    }

    private static JSONObject readJson(String url) throws Exception {
        HttpsURLConnection conn = null;
        try {
            conn = (HttpsURLConnection)new URL(url).openConnection();
            conn.setUseCaches(false);
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(8000);
            if (conn.getResponseCode() != 200) throw new java.io.IOException();
            try (InputStream stream = conn.getInputStream()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buffer = new byte[2048];
                int length;
                while ((length = stream.read(buffer)) != -1) {
                    if (bytes.size() + length > 65536) throw new java.io.IOException();
                    bytes.write(buffer, 0, length);
                }
                return new JSONObject(bytes.toString("UTF-8"));
            }
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void showWorkspace(String endpoint) {
        web = new WebView(this);
        WebSettings prefs = web.getSettings();
        prefs.setUserAgentString(prefs.getUserAgentString() + " AgentHubAndroid/0.1.5"
                + (Site.UPDATE_ROOT.isEmpty() ? "" : " AgentHubUpdates/1"));
        prefs.setJavaScriptEnabled(true);
        prefs.setDomStorageEnabled(true);
        prefs.setAllowContentAccess(false);
        prefs.setAllowFileAccess(false);
        prefs.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        activeSite = endpoint;
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                                       FileChooserParams params) {
                if (view != web || selection != null || !Site.allows(endpoint, view.getUrl())) return false;
                selection = callback;
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                        .putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                                "text/plain", "image/png", "image/jpeg", "application/pdf",
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
                try {
                    startActivityForResult(picker, UPLOAD);
                } catch (RuntimeException noPicker) {
                    finishSelection(null);
                    notifyUser("无法打开系统文件选择器");
                }
                return true;
            }
        });
        web.setDownloadListener((url, agent, disposition, type, size) -> {
            if (!endpoint.equals(activeSite) || !Site.isAttachment(endpoint, url)
                    || !Site.allows(endpoint, web.getUrl()) || pendingFile != null) return;
            pendingFile = url;
            String filename = "AgentHub-attachment";
            String prefix = "attachment; filename*=UTF-8''";
            if (disposition != null && disposition.startsWith(prefix)) {
                String name = Uri.decode(disposition.substring(prefix.length())).trim();
                if (name.length() <= 180 && !name.contains("/") && !name.contains("\\")
                        && name.matches("(?i)[^\\p{Cntrl}]+\\.(txt|md|markdown|log|csv|tsv|json|xml|yaml|yml|ini|conf|cfg|html?|png|jpe?g|gif|webp|bmp|pdf|docx|xlsx)")) filename = name;
            }
            Intent target = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType("application/octet-stream")
                    .putExtra(Intent.EXTRA_TITLE, filename);
            try {
                startActivityForResult(target, SAVE);
            } catch (RuntimeException noPicker) {
                pendingFile = null;
                notifyUser("无法打开系统保存对话框");
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (url.startsWith(endpoint + "/_agenthub/")) {
                    String action = Site.nativeAction(endpoint, url, request.isForMainFrame(),
                            request.hasGesture() && !request.isRedirect() && view == web);
                    if ("switch".equals(action)) {
                        address.setText(endpoint);
                        bar.setVisibility(View.VISIBLE);
                        address.requestFocus();
                        address.selectAll();
                    } else if ("update".equals(action)) {
                        checkUpdates();
                    }
                    return true;
                }
                return !Site.allows(endpoint, url);
            }

            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                if (Site.allows(endpoint, request.getUrl().toString())) return null;
                return new WebResourceResponse("text/plain", "utf-8", 403, "Blocked", null,
                        new ByteArrayInputStream(new byte[0]));
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && view == web) {
                    view.setVisibility(View.GONE);
                    bar.setVisibility(View.VISIBLE);
                    status.setText("页面加载失败，请检查网络后重新连接。");
                    status.setVisibility(View.VISIBLE);
                }
            }
        });
        status.setVisibility(View.GONE);
        root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        web.loadUrl(endpoint + "/");
    }

    private void notifyUser(String message) {
        runOnUiThread(() -> {
            if (!isDestroyed() && !isFinishing()) Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
        });
    }

    private void finishSelection(Uri value) {
        ValueCallback<Uri[]> callback = selection;
        selection = null;
        if (callback != null) callback.onReceiveValue(value == null ? null : new Uri[]{value});
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        boolean selected = uri != null && "content".equals(uri.getScheme()) && web != null
                && activeSite != null && Site.allows(activeSite, web.getUrl());
        if (request == UPLOAD) {
            finishSelection(selected ? uri : null);
        } else if (request == SAVE) {
            String url = pendingFile;
            pendingFile = null;
            if (!selected || !Site.isAttachment(activeSite, url)) return;
            String cookie = Site.sessionCookie(CookieManager.getInstance().getCookie(url));
            if (cookie == null) { notifyUser("请重新登录后再下载"); return; }
            worker.execute(() -> saveFile(url, cookie, uri));
        }
    }

    private void saveFile(String url, String cookie, Uri uri) {
        HttpsURLConnection conn = null;
        try {
            conn = (HttpsURLConnection)new URL(url).openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(15000);
            conn.setRequestProperty("Cookie", cookie);
            if (conn.getResponseCode() != 200
                    || !"application/octet-stream".equalsIgnoreCase(conn.getContentType())) {
                notifyUser("无法下载附件，请检查登录状态或文件权限");
                return;
            }
            long expected = conn.getContentLengthLong();
            long saved = 0;
            try (InputStream stream = conn.getInputStream();
                 OutputStream out = getContentResolver().openOutputStream(uri, "w")) {
                if (out == null) { notifyUser("无法写入所选文件"); return; }
                byte[] buffer = new byte[16384];
                int length;
                while ((length = stream.read(buffer)) != -1) {
                    out.write(buffer, 0, length);
                    saved += length;
                }
            }
            if (saved == 0 || (expected >= 0 && saved != expected)) {
                notifyUser("附件下载不完整，请重新保存");
                return;
            }
            notifyUser("附件已保存");
        } catch (Exception e) {
            notifyUser("保存附件失败，请重试");
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    @Override public void onBackPressed() {
        handleBack();
    }

    private void handleBack() {
        if (backPending || isFinishing() || isDestroyed()) return;
        if (web == null || web.getVisibility() != View.VISIBLE) {
            confirmExit();
            return;
        }
        if (bar.getVisibility() == View.VISIBLE) {
            address.setText(activeSite);
            bar.setVisibility(View.GONE);
            web.requestFocus();
            return;
        }
        // Let React consume the back action before using document-level history.
        WebView page = web;
        backPending = true;
        page.evaluateJavascript("!window.dispatchEvent(new Event('agenthub-back',{cancelable:true}))",
            consumed -> {
                backPending = false;
                if (isDestroyed() || isFinishing() || page != web || "true".equals(consumed)) return;
                if (page.canGoBack()) page.goBack();
                else confirmExit();
            });
    }

    private void confirmExit() {
        new android.app.AlertDialog.Builder(this)
                .setMessage("确定退出 AgentHub？")
                .setNegativeButton("取消", null)
                .setPositiveButton("退出", (dialog, which) -> finish())
                .show();
    }

    @Override protected void onDestroy() {
        worker.shutdownNow();
        removeBrowser();
        super.onDestroy();
    }
}
