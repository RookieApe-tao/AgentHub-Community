using System.Diagnostics;
using System.Text.Json;

namespace AgentHub;

internal static class Updates
{
    // Changing the workspace origin must never change the software publisher.
    private static readonly string Origin = "";
    private static readonly Version Current = typeof(Updates).Assembly.GetName().Version!;

    private static Version? Available(string json, Version current)
    {
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        if (root.GetProperty("platform").GetString() != "windows") throw new InvalidDataException();
        var raw = root.GetProperty("version").GetString();
        if (raw is null) return null;
        if (!Version.TryParse(raw, out var next) || next.Revision < 0 || next.ToString() != raw ||
            next.Major > 65535 || next.Minor > 65535 || next.Build > 65535 || next.Revision > 65535)
            throw new InvalidDataException();
        return next > current ? next : null;
    }

    internal static async Task CheckAsync(Form owner, HttpClient http, CancellationToken token)
    {
        try
        {
            if (Origin.Length == 0)
            {
                MessageBox.Show(owner, "此构建未配置更新源", "AgentHub");
                return;
            }
            var json = await http.GetStringAsync(Origin + "windows.json", token);
            token.ThrowIfCancellationRequested();
            var next = Available(json, Current);
            if (next is null)
            {
                MessageBox.Show(owner, $"当前版本 {Current}，暂无更高版本的安装包。", "AgentHub");
                return;
            }
            var result = MessageBox.Show(owner,
                $"当前版本 {Current}，可安装 {next}。\n将用浏览器打开官方安装描述文件。请核对签名和版本。独立 EXE 不会原位升级。\n继续前请保存工作。安装失败时保留原程序和数据，可稍后重试。",
                "AgentHub", MessageBoxButtons.OKCancel, MessageBoxIcon.Information);
            if (result == DialogResult.OK)
                Process.Start(new ProcessStartInfo(Origin + "AgentHub.appinstaller") { UseShellExecute = true });
        }
        catch (Exception)
        {
            if (!token.IsCancellationRequested)
                MessageBox.Show(owner, $"当前版本 {Current}。无法检查或打开更新，请检查网络、证书与默认浏览器后重试。现有工作台保持不变。", "AgentHub");
        }
    }

    internal static bool Test()
    {
        Version? Parse(string value) => Available($$"""{"platform":"windows","version":{{value}}}""", new Version(1, 2, 3, 4));
        if (Parse("null") != null || Parse("\"1.2.3.4\"") != null || Parse("\"1.2.2.9\"") != null ||
            Parse("\"1.2.3.5\"") != new Version(1, 2, 3, 5)) return false;
        foreach (var bad in new[] { "1.2", "1.2.3.65536", "https://example.org", "1.02.3.4" })
        {
            try { Parse(JsonSerializer.Serialize(bad)); return false; }
            catch (InvalidDataException) { }
        }
        return true;
    }
}
