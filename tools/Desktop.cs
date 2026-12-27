// Windows x64 desktop host. Web content has no bridge to native objects.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class Desktop
{
    const string Title = "Clip Archive";
    const string Project = "https://github.com/hym051230/Clip-Archive";
    internal const string Instance = @"Local\ClipArchive_Desktop";

    // Keep WebView2 locked to the local app. Only a user click on a named
    // repository destination may open the system browser.
    internal static bool IsProjectLink(string uri)
    {
        return uri == Project || uri == Project + "/releases" ||
               uri == Project + "/issues" || uri == Project + "/pulls" ||
               uri == Project + "/issues/new?template=bug.yml" ||
               uri == Project + "/issues/new?template=feature.yml";
    }

    static void OpenProjectLink(string uri, bool userInitiated)
    {
        if (!userInitiated || !IsProjectLink(uri)) return;
        try
        {
            Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true });
        }
        catch (System.ComponentModel.Win32Exception)
        {
            MessageBox.Show(Launcher.T("请在浏览器中打开以下地址", "Open this URL in your browser") +
                            Environment.NewLine + uri, Title);
        }
    }

    static async Task Attach(Form form, string url, string sdk, string profile, Action<string> upgrade, bool safeMode)
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(sdk);
        var options = safeMode ? new CoreWebView2EnvironmentOptions { AdditionalBrowserArguments = "--disable-gpu" } : null;
        var environment = await CoreWebView2Environment.CreateAsync(null, profile, options);
        if (form.IsDisposed) return;
        var view = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = form.BackColor };
        form.Controls.Add(view);
        view.BringToFront();
        await view.EnsureCoreWebView2Async(environment);
        if (form.IsDisposed) return;
        var core = view.CoreWebView2;
        // Hint only. Do not suspend timers or interrupt exports in the tray.
        Action memoryTarget = () => {
            if (view.IsDisposed || form.Disposing) return;
            try {
                core.MemoryUsageTargetLevel = form.Visible
                    ? CoreWebView2MemoryUsageTargetLevel.Normal : CoreWebView2MemoryUsageTargetLevel.Low;
            }
            catch (NotImplementedException) { } // Older installed WebView2 runtime.
            catch (NotSupportedException) { }
            catch (InvalidOperationException) { } // Renderer already closed.
            catch (System.Runtime.InteropServices.COMException) { }
        };
        form.VisibleChanged += (s, e) => memoryTarget();
        if (!form.Visible) memoryTarget();
        core.Settings.AreHostObjectsAllowed = false;
        core.Settings.UserAgent += " ClipArchiveDesktop/" + Launcher.Release;
        core.Settings.IsWebMessageEnabled = false;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
        core.DownloadStarting += (s, e) => e.Cancel = true;
        core.NewWindowRequested += (s, e) => {
            e.Handled = true;
            OpenProjectLink(e.Uri, e.IsUserInitiated);
        };
        core.FrameNavigationStarting += (s, e) => e.Cancel = true;
        core.NavigationStarting += (s, e) => {
            if (e.Uri == url + "/" || e.Uri.StartsWith(url + "/#", StringComparison.Ordinal)) return;
            e.Cancel = true;
            string target = DesktopUpgrade.Target(url, e.Uri, e.IsUserInitiated && !e.IsRedirected, Launcher.Release);
            if (target != null) {
                form.BeginInvoke(upgrade, new object[] { target });
                return;
            }
            OpenProjectLink(e.Uri, e.IsUserInitiated);
        };
        core.NavigationCompleted += (s, e) => { if (e.IsSuccess) view.Focus(); };
        core.Navigate(url + "/");
    }

    [DllImport("user32.dll")]
    static extern bool AllowSetForegroundWindow(int processId);

    // A shortcut launch can activate a window, but the existing process
    // handling the restore event may no longer have foreground permission.
    static void ShareActivation()
    {
        using (var self = Process.GetCurrentProcess())
        {
            foreach (var other in Process.GetProcessesByName(self.ProcessName))
            using (other)
            {
                try
                {
                    if (other.Id == self.Id || other.SessionId != self.SessionId) continue;
                    var module = other.MainModule;
                    if (module != null && String.Equals(module.FileName, Application.ExecutablePath,
                                      StringComparison.OrdinalIgnoreCase))
                        AllowSetForegroundWindow(other.Id);
                }
                catch (InvalidOperationException) { } // Already exited.
                catch (System.ComponentModel.Win32Exception) { } // Not accessible.
            }
        }
    }

    static string Diagnosis(bool safeMode)
    {
        return safeMode ? Launcher.T(
            "安全模式也未能启动。退出后，请运行 Clip Archive.exe --repair 修复运行组件。录像和设置会保留。",
            "Safe Mode also failed. After closing the app, run Clip Archive.exe --repair to rebuild its runtime. Your recordings and preferences will be kept.") :
            Launcher.T("请从开始菜单打开 Clip Archive (Safe Mode) 进行排查，安全模式使用单独的显示配置。",
                       "Try Clip Archive (Safe Mode) from Start. It uses a separate display profile.");
    }

    public static int Run(ProcessStartInfo start, string sdk, string profile, bool safeMode)
    {
        bool first;
        using (var instance = new Mutex(true, Instance, out first))
        using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, Instance + "_Show"))
        {
            if (!first)
            {
                try { ShareActivation(); }
                catch (System.ComponentModel.Win32Exception) { } // Still signal the running copy.
                catch (InvalidOperationException) { }
                show.Set();
                return 0;
            }
            start.EnvironmentVariables["CLIP_ARCHIVE_UPGRADE"] = "1";
            using (var process = Process.Start(start))
            using (var form = new Form())
            using (var tray = new NotifyIcon())
            using (var menu = new ContextMenuStrip())
            using (var timer = new System.Windows.Forms.Timer { Interval = 700 })
            {
                form.Text = Title + "  ·  v" + Launcher.Release +
                    (safeMode ? Launcher.T("  ·  安全模式", "  ·  Safe Mode") : "");
                form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                form.BackColor = Color.FromArgb(12, 14, 17);
                form.MinimumSize = new Size(840, 570);
                var area = Screen.PrimaryScreen.WorkingArea;
                form.Size = new Size(Math.Min(area.Width, 1480), Math.Min(area.Height, 960));
                form.StartPosition = FormStartPosition.CenterScreen;
                form.Controls.Add(new Label {
                    Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = Color.FromArgb(100, 240, 192),
                    Font = new Font("Segoe UI", 20, FontStyle.Bold), Text = Title
                });
                var window = new TrayWindow(form, tray, Path.Combine(Path.GetDirectoryName(profile), "preferences.json"));
                menu.Items.Add("打开 / Open", null, (s, e) => window.Restore());
                menu.Items.Add("重置窗口位置 / Reset window position", null, (s, e) => window.Restore(true));
                menu.Items.Add("退出 / Quit", null, (s, e) => window.Quit());
                tray.ContextMenuStrip = menu;
                tray.Text = Title;
                tray.Icon = form.Icon;
                int result = 0;
                bool detached = false;
                Action<string> upgrade = async version => {
                    if (window.Upgrading || form.IsDisposed || detached || process.HasExited) return;
                    window.Upgrading = true;
                    form.Enabled = false;
                    timer.Stop();
                    try {
                        await DesktopUpgrade.Apply(process, Path.Combine(Path.GetDirectoryName(profile), "updates"), version);
                        window.Upgrading = false;
                        window.Quit();
                    }
                    catch (Exception error) {
                        window.Upgrading = false;
                        if (form.IsDisposed) return;
                        form.Enabled = true;
                        string message = error.Message == "BUSY" ?
                            Launcher.T("请在游戏退出、任务结束或暂停后再升级。", "Close the game and finish or pause tasks before upgrading.") :
                            Launcher.T("无法完成升级。请重新检查更新，或在文件位置手动运行安装包。",
                                "Update could not finish. Check for updates again or run the installer from its folder.");
                        if (process.HasExited) message = Launcher.T("请从开始菜单重新打开 Clip Archive，再重试。",
                            "Reopen Clip Archive from Start and try again.");
                        MessageBox.Show(form, message, Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        if (process.HasExited) window.Quit();
                        else timer.Start();
                    }
                };
                timer.Tick += (s, e) => {
                    if (show.WaitOne(0)) window.Restore();
                    if (process.HasExited && !detached) {
                        result = 1;
                        timer.Stop();
                        MessageBox.Show(form, Launcher.T("本地服务已退出。", "The local service exited.") +
                            Environment.NewLine + Diagnosis(safeMode), Title);
                        window.Quit();
                    }
                };
                form.Shown += async delegate {
                    try {
                        var line = process.StandardOutput.ReadLineAsync();
                        Uri origin;
                        if (await Task.WhenAny(line, Task.Delay(60000)) != line)
                            throw new IOException(Launcher.T("本地服务启动超时。", "Local service startup timed out."));
                        if (!Uri.TryCreate(line.Result, UriKind.Absolute, out origin) ||
                            origin.Scheme != "http" || origin.Host != "127.0.0.1" ||
                            origin.Port < 1024 || !String.IsNullOrEmpty(origin.UserInfo))
                            throw new IOException(Launcher.T("本地服务启动失败。", "The local service could not start."));
                        if (form.IsDisposed) return;
                        string url = "http://127.0.0.1:" + origin.Port;
                        timer.Start();
                        try { await Attach(form, url, sdk, profile, upgrade, safeMode); }
                        catch (Exception) {
                            if (form.IsDisposed) return;
                            timer.Stop();
                            MessageBox.Show(form, "WebView2 不可用，将在默认浏览器中打开。 / Opening in your browser because WebView2 is unavailable.", Title);
                            Process.Start(url + "/");
                            process.StandardInput.WriteLine("detach");
                            detached = true;
                            window.Quit();
                        }
                    }
                    catch (Exception ex) {
                        if (form.IsDisposed) return;
                        result = 1;
                        MessageBox.Show(form, ex.Message + Environment.NewLine + Diagnosis(safeMode),
                            Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                        window.Quit();
                    }
                };
                Application.Run(form);
                tray.Visible = false;
                // The service watches stdin. Closing the window pauses work even
                // if the native process exits unexpectedly. User exports finish.
                process.StandardInput.Close();
                return result;
            }
        }
    }
}
