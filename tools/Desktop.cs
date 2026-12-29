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

    // The status panel belongs to WinForms, not the renderer. A failure can
    // therefore be handled while the service continues exports and indexing.
    internal sealed class Surface : TableLayoutPanel
    {
        readonly Label step, detail;
        readonly FlowLayoutPanel actions;
        readonly Form form;
        readonly bool safeMode;
        readonly System.Windows.Forms.Timer deadline = new System.Windows.Forms.Timer { Interval = 35000 };
        int generation;
        Control current;
        Action retry;

        internal Surface(Form form, bool safeMode, Action browser, Action quit)
        {
            this.form = form;
            this.safeMode = safeMode;
            Dock = DockStyle.Fill;
            ColumnCount = 1;
            ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            RowCount = 6;
            RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            for (int i = 0; i < 4; ++i) RowStyles.Add(new RowStyle(SizeType.AutoSize));
            RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            var mint = Color.FromArgb(100, 240, 192);
            Controls.Add(new Label {
                Text = Title, Anchor = AnchorStyles.None, AutoSize = true, ForeColor = mint,
                Font = new Font("Segoe UI", 26, FontStyle.Bold), Margin = new Padding(0, 0, 0, 14)
            }, 0, 1);
            step = new Label {
                Text = Launcher.T("正在启动本地服务…", "Starting the local service…"), AutoSize = true,
                Font = new Font("Segoe UI", 13), Anchor = AnchorStyles.None, ForeColor = Color.White
            };
            Controls.Add(step, 0, 2);
            detail = new Label {
                Text = "", AutoSize = true, TextAlign = ContentAlignment.MiddleCenter, MaximumSize = new Size(600, 0),
                Font = new Font("Segoe UI", 10), Anchor = AnchorStyles.None, ForeColor = Color.FromArgb(180, 190, 201),
                Margin = new Padding(24, 14, 24, 18)
            };
            Controls.Add(detail, 0, 3);
            actions = new FlowLayoutPanel { Anchor = AnchorStyles.None, AutoSize = true, Visible = false };
            actions.Controls.Add(Command(Launcher.T("重试", "Retry"), () => retry(), true));
            actions.Controls.Add(Command(Launcher.T("在浏览器中打开", "Open in browser"), browser, false));
            actions.Controls.Add(Command(Launcher.T("退出", "Quit"), quit, false));
            Controls.Add(actions, 0, 4);
            form.Controls.Add(this);
            deadline.Tick += (s, e) => Failed(generation,
                Launcher.T("界面加载超时", "The interface took too long to load"));
        }

        static Button Command(string label, Action action, bool primary)
        {
            var button = new Button {
                AutoSize = true, Text = label, FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 10, FontStyle.Bold),
                BackColor = primary ? Color.FromArgb(100, 240, 192) : Color.FromArgb(41, 45, 51),
                ForeColor = primary ? Color.FromArgb(12, 15, 17) : Color.White,
                Padding = new Padding(18, 6, 18, 6), Margin = new Padding(5)
            };
            button.FlatAppearance.BorderSize = 0;
            button.Click += (s, e) => action();
            return button;
        }

        internal void Open(string url, string sdk, string profile, Action<string> upgrade)
        {
            retry = () => Start(url, sdk, profile, upgrade);
            retry();
        }

        internal bool Active(int ticket)
        {
            return generation == ticket && !IsDisposed && !form.IsDisposed && !form.Disposing;
        }

        // Invalidate all pending continuations before disposing the old web
        // control. A delayed navigation must not replace a newer session.
        internal int BeginLoad()
        {
            int ticket = ++generation;
            actions.Visible = false;
            detail.Text = "";
            step.Text = Launcher.T("正在打开录像库…", "Opening the clip library…");
            Visible = true;
            BringToFront();
            deadline.Start();
            return ticket;
        }

        async void Start(string url, string sdk, string profile, Action<string> upgrade)
        {
            int ticket = BeginLoad();
            try { await Attach(this, ticket, form, url, sdk, profile, upgrade, safeMode); }
            catch (Exception) { Failed(ticket, Launcher.T("无法启动 WebView2", "WebView2 could not start")); }
        }

        internal void Mount(Control view)
        {
            current = view;
            form.Controls.Add(view);
            BringToFront();
        }

        internal void Ready(int ticket)
        {
            if (!Active(ticket)) return;
            deadline.Stop();
            Visible = false;
            if (current != null && form.Visible) current.Focus();
        }

        internal void Failed(int ticket, string message)
        {
            if (!Active(ticket)) return;
            ++generation;
            deadline.Stop();
            var failed = current;
            current = null;
            step.Text = message;
            detail.Text = Launcher.T("重试只会重载界面，后台任务继续运行。",
                "Retry reloads only the interface. Background tasks keep running.") +
                Environment.NewLine + Diagnosis(safeMode);
            actions.Visible = true;
            Visible = true;
            BringToFront();
            if (form.Visible) actions.Controls[0].Focus();
            // WebView2 must not be destroyed inside its own event callback.
            if (failed != null) form.BeginInvoke((Action)delegate { if (!failed.IsDisposed) failed.Dispose(); });
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { ++generation; deadline.Dispose(); }
            base.Dispose(disposing);
        }
    }

    static bool loaderReady;

    static async Task Attach(Surface surface, int ticket, Form form, string url, string sdk, string profile,
                             Action<string> upgrade, bool safeMode)
    {
        // This SDK setter is process-wide and illegal after the first
        // environment has been created. All calls run on the UI thread.
        if (!loaderReady)
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(sdk);
            loaderReady = true;
        }
        var options = safeMode ? new CoreWebView2EnvironmentOptions { AdditionalBrowserArguments = "--disable-gpu" } : null;
        var environment = await CoreWebView2Environment.CreateAsync(null, profile, options);
        if (!surface.Active(ticket)) return;
        var view = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = form.BackColor };
        surface.Mount(view);
        await view.EnsureCoreWebView2Async(environment);
        if (!surface.Active(ticket)) return;
        var core = view.CoreWebView2;
        // Hint only. Do not suspend timers or interrupt exports in the tray.
        EventHandler memoryTarget = (sender, args) => {
            if (view.IsDisposed || !surface.Active(ticket)) return;
            try {
                core.MemoryUsageTargetLevel = form.Visible
                    ? CoreWebView2MemoryUsageTargetLevel.Normal : CoreWebView2MemoryUsageTargetLevel.Low;
            }
            catch (NotImplementedException) { } // Older installed WebView2 runtime.
            catch (NotSupportedException) { }
            catch (InvalidOperationException) { } // Renderer already closed.
            catch (System.Runtime.InteropServices.COMException) { }
        };
        form.VisibleChanged += memoryTarget;
        view.Disposed += (s, e) => form.VisibleChanged -= memoryTarget;
        if (!form.Visible) memoryTarget(form, EventArgs.Empty);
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
            if (surface.Active(ticket)) OpenProjectLink(e.Uri, e.IsUserInitiated);
        };
        core.FrameNavigationStarting += (s, e) => e.Cancel = true;
        ulong? navigation = null;
        core.NavigationStarting += (s, e) => {
            if (!surface.Active(ticket)) { e.Cancel = true; return; }
            if (e.Uri == url + "/" || e.Uri.StartsWith(url + "/#", StringComparison.Ordinal))
            {
                navigation = e.NavigationId;
                return;
            }
            e.Cancel = true;
            string target = DesktopUpgrade.Target(url, e.Uri, e.IsUserInitiated && !e.IsRedirected, Launcher.Release);
            if (target != null) {
                form.BeginInvoke(upgrade, new object[] { target });
                return;
            }
            OpenProjectLink(e.Uri, e.IsUserInitiated);
        };
        core.NavigationCompleted += (s, e) => {
            // Blocked external links also raise a completion event. Only act
            // on the last local navigation, never those cancellations.
            if (navigation != e.NavigationId) return;
            if (e.IsSuccess) surface.Ready(ticket);
            else surface.Failed(ticket, Launcher.T("无法加载本地页面", "The local page could not load"));
        };
        core.ProcessFailed += (s, e) => {
            if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
                surface.Failed(ticket, Launcher.T("桌面界面意外关闭", "The desktop view closed unexpectedly"));
        };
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
                var window = new TrayWindow(form, tray, Path.Combine(Path.GetDirectoryName(profile), "preferences.json"), safeMode);
                menu.Items.Add("打开 / Open", null, (s, e) => window.Restore());
                menu.Items.Add("重置窗口位置 / Reset window position", null, (s, e) => window.Restore(true));
                menu.Items.Add("退出 / Quit", null, (s, e) => window.Quit());
                tray.ContextMenuStrip = menu;
                tray.Text = Title;
                tray.Icon = form.Icon;
                int result = 0;
                bool detached = false;
                string url = null;
                var surface = new Surface(form, safeMode, () => {
                    if (url == null || window.Upgrading || detached || process.HasExited) return;
                    try {
                        // Never detach on failure. Browser fallback requires an
                        // explicit click and only opens the validated loopback URL.
                        Process.Start(url + "/");
                        process.StandardInput.WriteLine("detach");
                        detached = true;
                        timer.Stop();
                        window.Quit();
                    }
                    catch (Exception) {
                        MessageBox.Show(form, Launcher.T("打开默认浏览器失败，请重试桌面界面。",
                            "The default browser could not open. Retry the desktop view."), Title,
                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    }
                }, window.Quit);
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
                    if (url != null && process.HasExited && !detached) {
                        result = 1;
                        timer.Stop();
                        window.Restore();
                        MessageBox.Show(form, Launcher.T("本地服务已退出。", "The local service exited.") +
                            Environment.NewLine + Diagnosis(safeMode), Title);
                        window.Quit();
                    }
                };
                form.Shown += async delegate {
                    try {
                        timer.Start();
                        var line = process.StandardOutput.ReadLineAsync();
                        Uri origin;
                        if (await Task.WhenAny(line, Task.Delay(60000)) != line)
                            throw new IOException(Launcher.T("本地服务启动超时。", "Local service startup timed out."));
                        if (!Uri.TryCreate(line.Result, UriKind.Absolute, out origin) ||
                            origin.Scheme != "http" || origin.Host != "127.0.0.1" ||
                            origin.Port < 1024 || !String.IsNullOrEmpty(origin.UserInfo))
                            throw new IOException(Launcher.T("本地服务启动失败。", "The local service could not start."));
                        if (form.IsDisposed) return;
                        url = "http://127.0.0.1:" + origin.Port;
                        surface.Open(url, sdk, profile, upgrade);
                    }
                    catch (Exception ex) {
                        if (form.IsDisposed) return;
                        result = 1;
                        timer.Stop();
                        window.Restore();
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
