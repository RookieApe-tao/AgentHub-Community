using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Text.Json;

namespace AgentHub;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Contains("--test-updates")) return Updates.Test() ? 0 : 1;
        ApplicationConfiguration.Initialize();
        bool test = args.Contains("--smoke-test") || args.Contains("--smoke-local");
        using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
        {
            Timeout = TimeSpan.FromSeconds(12),
            MaxResponseContentBufferSize = 65536
        };
        using var window = new Workspace(client, test, args.Contains("--smoke-local"));
        Application.Run(window);
        return test && !window.Passed ? 1 : 0;
    }
}

internal sealed class Workspace : Form
{
    private const string Local = "http://127.0.0.1:18781";
    private readonly HttpClient http;
    private readonly bool test;
    private readonly string folder;
    private readonly TextBox address = new() { Dock = DockStyle.Fill, Margin = new Padding(8, 6, 8, 0) };
    private readonly Button connect = new() { Text = "连接", Dock = DockStyle.Fill };
    private readonly Button update = new() { Text = "检查更新", Dock = DockStyle.Fill };
    private readonly CancellationTokenSource lifetime = new();
    private readonly Label status = new() { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter };
    private WebView2? browser;
    internal bool Passed { get; private set; }

    internal Workspace(HttpClient http, bool test, bool local)
    {
        this.http = http;
        this.test = test;
        folder = test ? Path.Join(Path.GetTempPath(), "AgentHubSmoke-" + Guid.NewGuid().ToString("N"))
                      : Path.Join(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AgentHub");
        Text = "AgentHub · 用户工作台";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Microsoft YaHei UI", 10);
        Size = new Size(1280, 820);
        MinimumSize = new Size(700, 500);
        StartPosition = FormStartPosition.CenterScreen;
        if (test) { WindowState = FormWindowState.Minimized; ShowInTaskbar = false; }
        var bar = new TableLayoutPanel { Dock = DockStyle.Top, Height = 50, ColumnCount = 4,
            Padding = new Padding(8, 4, 8, 4), BackColor = Color.White };
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 86));
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 110));
        bar.Controls.Add(new Label { Text = "AgentHub", Font = new Font(Font, FontStyle.Bold),
            ForeColor = Color.Teal, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter });
        bar.Controls.Add(address);
        bar.Controls.Add(connect);
        bar.Controls.Add(update);
        update.Click += async (_, _) =>
        {
            update.Enabled = false;
            try { await Updates.CheckAsync(this, http, lifetime.Token); }
            finally { if (!IsDisposed) update.Enabled = true; }
        };
        FormClosed += (_, _) => { lifetime.Cancel(); lifetime.Dispose(); };
        Controls.Add(status);
        Controls.Add(bar);
        connect.Click += async (_, _) => await ConnectAsync();
        address.KeyDown += async (_, e) =>
        {
            if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; await ConnectAsync(); }
        };
        Shown += async (_, _) =>
        {
            address.Text = local ? Local : string.Empty;
            try
            {
                var file = Path.Join(folder, "site.txt");
                if (!test && File.Exists(file)) address.Text = await File.ReadAllTextAsync(file);
            }
            catch (Exception ex) when (ex is UnauthorizedAccessException or IOException) { }
            address.PlaceholderText = "请输入可信 HTTPS 用户站根地址";
            if (address.TextLength > 0) await ConnectAsync();
        };
    }

    private static bool Allowed(string url, Uri origin)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) ||
            uri.GetLeftPart(UriPartial.Authority) != origin.GetLeftPart(UriPartial.Authority)) return false;
        var path = Uri.UnescapeDataString(uri.AbsolutePath).TrimStart('/').ToLowerInvariant();
        return !path.StartsWith("admin") && !path.StartsWith("api/v1/admin");
    }

    private static bool Preview(string url, Uri origin)
    {
        string prefix = "blob:" + origin.GetLeftPart(UriPartial.Authority) + "/";
        return url.StartsWith(prefix, StringComparison.Ordinal) &&
            Guid.TryParseExact(url[prefix.Length..], "D", out _);
    }

    private static bool Live(string url, Uri origin)
    {
        var source = origin.GetLeftPart(UriPartial.Authority);
        string prefix = (origin.Scheme == "https" ? "wss" : "ws") + source[origin.Scheme.Length..] + "/api/v1/live/";
        return url.StartsWith(prefix, StringComparison.Ordinal) &&
            !url.Contains("..") && !url.Contains('\\') && !url.Contains('%');
    }

    private async Task ConnectAsync()
    {
        if (!connect.Enabled) return;
        connect.Enabled = address.Enabled = false;
        browser?.Dispose();
        browser = null;
        status.Text = "正在验证用户站点…";
        try
        {
            string raw = address.Text.Trim().TrimEnd('/');
            if (!Uri.TryCreate(raw, UriKind.Absolute, out var site) ||
                site.Host.Length == 0 || site.UserInfo.Length != 0 || raw.Contains('@') ||
                site.AbsolutePath != "/" || site.Query.Length != 0 || site.Fragment.Length != 0 ||
                (site.Scheme != "https" && raw != Local))
                throw new InvalidOperationException("请输入可信 HTTPS 用户站根地址，或 " + Local);
            var config = await http.GetStringAsync(new Uri(site, "/api/v1/site"));
            using var json = JsonDocument.Parse(config);
            if (json.RootElement.ValueKind != JsonValueKind.Object ||
                !json.RootElement.TryGetProperty("registration_open", out var open) ||
                open.ValueKind is not (JsonValueKind.False or JsonValueKind.True))
                throw new InvalidOperationException("该地址不是 AgentHub 用户站。");
            if (IsDisposed) return;
            Directory.CreateDirectory(folder);
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Join(folder, "WebView2"));
            if (IsDisposed) return;
            var web = new WebView2 { Dock = DockStyle.Fill };
            browser = web;
            Controls.Add(web);
            web.BringToFront();
            await web.EnsureCoreWebView2Async(env);
            var core = web.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.NavigationStarting += (_, e) => e.Cancel = !Allowed(e.Uri, site);
            core.FrameNavigationStarting += (_, e) => e.Cancel = !Allowed(e.Uri, site) && !Preview(e.Uri, site);
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += (_, e) =>
            {
                if (!Allowed(e.Request.Uri, site) && !Preview(e.Request.Uri, site) && !Live(e.Request.Uri, site))
                    e.Response = env.CreateWebResourceResponse(null, 403, "Blocked", "");
            };
            address.Text = site.GetLeftPart(UriPartial.Authority);
            if (!test) await File.WriteAllTextAsync(Path.Join(folder, "site.txt"), address.Text);
            core.Navigate(site.AbsoluteUri);
            if (test)
            {
                for (int i = 0; i < 40; i++)
                {
                    await Task.Delay(300);
                    if (await core.ExecuteScriptAsync("!!document.querySelector('input[type=password]')") == "true")
                    {
                        Passed = !Allowed(new Uri(site, "/admin").AbsoluteUri, site) && !Allowed("https://example.org/", site);
                        break;
                    }
                }
                Close();
            }
        }
        catch (Exception e)
        {
            browser?.Dispose();
            browser = null;
            status.Text = e switch
            {
                WebView2RuntimeNotFoundException => "请安装 Microsoft Edge WebView2 运行时。",
                InvalidOperationException => e.Message,
                _ => "连接失败，请检查用户站地址、证书及网络后重试。"
            };
            if (test) Close();
        }
        finally
        {
            if (!IsDisposed) connect.Enabled = address.Enabled = true;
        }
    }
}
