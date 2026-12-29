// Clip Archive for Windows. This launcher can only install the pinned resources
// embedded at build time. It never accepts a remote manifest or an install URL.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Clip Archive")]
[assembly: AssemblyProduct("Clip Archive")]
[assembly: AssemblyCompany("往事却寻")]
[assembly: AssemblyCopyright("Copyright © 2026 往事却寻")]
[assembly: AssemblyVersion(Launcher.Release + ".0")]
[assembly: AssemblyFileVersion(Launcher.Release + ".0")]

internal static class Launcher
{
    const string Product = "Clip Archive";
    internal const string Release = "2.2.4";
    static bool Chinese = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh";
    internal static string T(string zh, string en) { return Chinese ? zh : en; }

    static readonly string Script = Path.Combine("app", "app.py");
    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    const string Inventory = "integrity.tsv";

    internal static bool Ready(string home) { return RuntimeIssue(home) == null; }

    // Record the files extracted from the pinned packages and the embedded
    // payload. Nothing in the library, WebView profiles or exports is indexed.
    static void WriteInventory(string home)
    {
        var files = Directory.GetFiles(home, "*", SearchOption.AllDirectories)
            .Select(path => path.Substring(home.Length + 1)).ToArray();
        File.WriteAllLines(Path.Combine(home, "installed.txt"), files.Concat(new[] { Inventory }));
        File.WriteAllLines(Path.Combine(home, Inventory), files.Concat(new[] { "installed.txt" }).Select(name => {
            var file = new FileInfo(Path.Combine(home, name));
            return String.Join("\t", name, file.Length.ToString(CultureInfo.InvariantCulture),
                file.LastWriteTimeUtc.Ticks.ToString(CultureInfo.InvariantCulture), Hash(file.FullName));
        }));
    }

    // Fast damage detection, not a substitute for checking the installer
    // signature. Hash the application, bootstrap and changed dependencies.
    internal static string RuntimeIssue(string home)
    {
        var missing = T("缺少运行组件。", "Runtime files are missing.");
        var damaged = T("运行组件或清单已损坏。", "Runtime files or the manifest are damaged.");
        try
        {
            var marker = new FileInfo(Path.Combine(home, "ready"));
            var manifest = new FileInfo(Path.Combine(home, "installed.txt"));
            var inventory = new FileInfo(Path.Combine(home, Inventory));
            if (!marker.Exists || !manifest.Exists || !inventory.Exists) return missing;
            if (marker.Length > 64 || manifest.Length > 2 * 1024 * 1024 || inventory.Length > 4 * 1024 * 1024 ||
                File.ReadAllText(marker.FullName) != Release) return damaged;
            var names = new HashSet<string>(File.ReadAllLines(manifest.FullName), StringComparer.OrdinalIgnoreCase);
            if (!names.Remove(Inventory) || !names.Add("installed.txt") ||
                !new[] { "ready", "python.exe", "pythonw.exe", Script, @"desktop\WebView2Loader.dll",
                         @"desktop\Microsoft.Web.WebView2.Core.dll", @"desktop\Microsoft.Web.WebView2.WinForms.dll" }
                    .All(names.Contains)) return damaged;
            foreach (var row in File.ReadLines(inventory.FullName))
            {
                var fields = row.Split('\t');
                string name = fields[0];
                long size, ticks;
                if (fields.Length != 4 || !names.Remove(name) || fields[3].Length != 64 ||
                    name.IndexOfAny(new[] { '/', ':' }) >= 0 ||
                    name.Split('\\').Any(part => part.Length == 0 || part == "." || part == "..") ||
                    !Int64.TryParse(fields[1], NumberStyles.None, CultureInfo.InvariantCulture, out size) ||
                    !Int64.TryParse(fields[2], NumberStyles.None, CultureInfo.InvariantCulture, out ticks))
                    return damaged;
                var file = new FileInfo(Path.Combine(home, name));
                if (!file.Exists) return missing;
                if (file.Length != size || (file.Attributes & FileAttributes.ReparsePoint) != 0) return damaged;
                if ((file.LastWriteTimeUtc.Ticks != ticks || !name.StartsWith(@"packages\", StringComparison.OrdinalIgnoreCase)
                    && (file.Length <= 1024 * 1024 || name.StartsWith(@"app\", StringComparison.OrdinalIgnoreCase))) &&
                    Hash(file.FullName) != fields[3]) return damaged;
            }
            return names.Count == 0 ? null : damaged;
        }
        catch (ArgumentException) { return damaged; }
        catch (NotSupportedException) { return damaged; }
        catch (IOException) { return T("无法读取运行组件。", "Runtime files could not be read."); }
        catch (UnauthorizedAccessException) { return T("无法访问运行组件。", "Access to runtime files was denied."); }
    }

    internal static string Hash(string path)
    {
        using (var sha = SHA256.Create())
        using (var file = File.OpenRead(path))
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
    }

    // A verified download can be reused if a later step fails.
    static string Fetch(string root, string[] item, Action<long> report)
    {
        string digest = item[2];
        var url = new Uri(item[3]);
        long expected = long.Parse(item[1]);
        if (url.Scheme != "https" || (url.Host != "www.python.org" && url.Host != "files.pythonhosted.org"))
            throw new InvalidDataException(T("下载地址无效。", "Invalid download address."));
        string dest = Path.Combine(root, digest + ".download");
        if (File.Exists(dest) && new FileInfo(dest).Length == expected && Hash(dest) == digest)
        {
            report(expected);
            return dest;
        }
        // A damaged cache entry should not be overwritten until the complete
        // replacement has passed both the length and SHA-256 checks.
        string part = dest + "." + Guid.NewGuid().ToString("N") + ".part";
        try
        {
            Download(url, expected, part, report);
            if (!String.Equals(Hash(part), digest, StringComparison.Ordinal))
                throw new InvalidDataException(T("SHA-256 校验未通过，已停止安装。", "SHA-256 mismatch. Installation stopped."));
            if (File.Exists(dest)) File.Replace(part, dest, null);
            else File.Move(part, dest);
            return dest;
        }
        finally { File.Delete(part); }
    }

    static void Download(Uri url, long expected, string part, Action<long> report)
    {
        var request = WebRequest.CreateHttp(url);
        request.Timeout = 60000;
        request.ReadWriteTimeout = 60000;
        request.UserAgent = "ClipArchive/" + Release;
        request.AllowAutoRedirect = false;
        using (var response = (HttpWebResponse)request.GetResponse())
        using (var stream = response.GetResponseStream())
        using (var writer = new FileStream(part, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            if (response.StatusCode != HttpStatusCode.OK)
                throw new IOException(T("下载服务暂不可用。", "Download service unavailable."));
            byte[] buf = new byte[131072];
            int n;
            long count = 0, last = 0;
            while ((n = stream.Read(buf, 0, buf.Length)) > 0)
            {
                count += n;
                if (count > expected) throw new InvalidDataException(T("下载大小异常。", "Unexpected download size."));
                writer.Write(buf, 0, n);
                if (count - last >= 262144 || count == expected)
                {
                    report(count);
                    last = count;
                }
            }
            if (count != expected) throw new IOException(T("下载不完整，请重试。", "Incomplete download. Please retry."));
        }
    }

    static ProcessStartInfo Python(string home, string args, bool console)
    {
        var info = new ProcessStartInfo(Path.Combine(home, console ? "python.exe" : "pythonw.exe"), args);
        info.UseShellExecute = false;
        info.WorkingDirectory = home;
        info.CreateNoWindow = true;
        info.EnvironmentVariables["CLIP_ARCHIVE_PICKER"] = Application.ExecutablePath;
        info.EnvironmentVariables.Remove("IMAGEIO_FFMPEG_EXE");
        return info;
    }

    internal static void CheckRuntime(string path)
    {
        string check = "-B -c \"import app, imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_version())\"";
        var start = Python(path, check, true);
        start.EnvironmentVariables["LOCALAPPDATA"] = path;
        start.RedirectStandardError = true;
        start.RedirectStandardOutput = true;
        using (var child = Process.Start(start))
        {
            var errors = child.StandardError.ReadToEndAsync();
            var output = child.StandardOutput.ReadToEndAsync();
            if (!child.WaitForExit(90000))
            {
                child.Kill();
                throw new IOException(T("运行环境检查超时。", "Runtime check timed out."));
            }
            if (child.ExitCode != 0 || String.IsNullOrWhiteSpace(output.Result))
                throw new IOException(T("无法加载运行环境。", "Unable to load the runtime.") + "\n" + errors.Result);
        }
    }

    internal static string[][] Packages()
    {
        using (var input = new StreamReader(Resource("windows.lock")))
            return input.ReadToEnd().Split(new[] {'\r','\n'}, StringSplitOptions.RemoveEmptyEntries)
                .Select(line => line.Split(' ')).ToArray();
    }

    // A Windows scanner may briefly keep the just-verified interpreter open.
    // Reuse this staging directory on a transient lock instead of unpacking again.
    static void Activate(string stage, string home)
    {
        for (int attempt = 0; ; attempt++)
        {
            try { Directory.Move(stage, home); return; }
            catch (IOException) { if (attempt == 5 || Directory.Exists(home)) throw; }
            catch (UnauthorizedAccessException) { if (attempt == 5 || Directory.Exists(home)) throw; }
            Thread.Sleep(50 << attempt);
        }
    }

    internal static void ActivateWithRollback(string stage, string home)
    {
        // Keep the existing directory intact until the replacement is ready.
        // A damaged runtime may contain additions that setup does not own.
        string prior = null;
        if (Directory.Exists(home))
        {
            prior = home + ".old-" + Guid.NewGuid().ToString("N").Substring(0, 8);
            Directory.Move(home, prior);
        }
        try { Activate(stage, home); }
        catch
        {
            if (prior != null && !Directory.Exists(home)) Activate(prior, home);
            throw;
        }
    }

    internal static void Prepare(string root, Action<int, string> report, bool rebuild = false)
    {
        string home = Path.Combine(root, Release);
        if (!rebuild && Ready(home)) { CheckRuntime(home); return; }
        Directory.CreateDirectory(root);
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        var items = Packages();
        string stage = Path.Combine(root, "install-" + Guid.NewGuid().ToString("N").Substring(0, 12));
        Directory.CreateDirectory(stage);
        try
        {
            long total = items.Sum(item => long.Parse(item[1]));
            long offset = 0;
            foreach (var item in items)
            {
                string label = item[0].Replace("/", " ");
                report((int)(offset * 95 / total), T("检查缓存或下载", "Checking cache or downloading") + "  ·  " + label);
                string file = Fetch(root, item, n => report((int)((offset + n) * 95 / total),
                    String.Format("{0}    {1:0.0} / {2:0.0} MB", label, (offset+n)/1e6, total/1e6)));
                offset += long.Parse(item[1]);
                report((int)(offset * 95 / total), T("正在解压", "Extracting") + "  ·  " + label);
                string dest = item[0].StartsWith("Python/") ? stage : Path.Combine(stage, "packages");
                ZipFile.ExtractToDirectory(file, dest);
            }
            File.WriteAllText(Path.Combine(stage, "python314._pth"),
                "python314.zip\r\n.\r\npackages\r\napp\r\n", Encoding.ASCII);
            using (var zip = new ZipArchive(Resource("app.zip"), ZipArchiveMode.Read))
                zip.ExtractToDirectory(Path.Combine(stage, "app"));
            using (var zip = new ZipArchive(Resource("desktop.zip"), ZipArchiveMode.Read))
                zip.ExtractToDirectory(Path.Combine(stage, "desktop"));
            report(97, T("正在检查视频解码与导出功能…", "Checking video decoding and export…"));
            CheckRuntime(stage);
            File.WriteAllText(Path.Combine(stage, "ready"), Release);
            WriteInventory(stage);
            if (!Ready(stage)) throw new IOException(T("安装文件缺失。", "Missing installation files."));
            ActivateWithRollback(stage, home);
        }
        finally
        {
            if (Directory.Exists(stage))
                try { Directory.Delete(stage, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    static void Sandbox(string[] args)
    {
        bool temporary = args.Length == 1;
        string folder = temporary ? Path.Combine(Path.GetTempPath(), "clip-check-" + Guid.NewGuid().ToString("N"))
            : Path.GetFullPath(args[1]);
        if (args.Length > 2 || File.Exists(folder) || Directory.Exists(folder))
            throw new IOException("--prepare requires a new, unused directory.");
        string root = Path.Combine(folder, "ClipArchive", "runtime");
        try
        {
            Prepare(root, (p, text) => { });
            CheckRuntime(Path.Combine(root, Release));
        }
        finally
        {
            if (temporary && Directory.Exists(folder)) Directory.Delete(folder, true);
        }
    }

    static void Install(Installation app, bool desktop, Action<int, string> report, string previous = null,
                        bool rebuild = false)
    {
        bool owner;
        using (var guard = new Mutex(false, app.SetupMutex, out owner))
        {
            if (!owner) throw new IOException(T("另一个安装程序正在运行。", "Another installer is running."));
            app.CheckVersion();
            if (previous != null && !app.MatchesEntry(previous))
                throw new IOException(T("升级前版本已变化，请重新检查更新。", "Installed version changed. Check again."));
            app.RequireIdle(true);
            Prepare(app.Root, report, rebuild);
            app.RequireIdle(true);
            report(99, T("正在创建启动入口…", "Creating shortcuts…"));
            app.Publish(Application.ExecutablePath, desktop);
            report(100, T("安装完成", "Installed"));
        }
    }

    // No change is made on an early exit, missing consent or a broken pipe.
    internal static bool ConfirmUpdate(int timeout)
    {
        var output = Console.OpenStandardOutput();
        byte[] ready = Encoding.ASCII.GetBytes("READY\n");
        output.Write(ready, 0, ready.Length);
        output.Flush();
        var response = Task.Run(() => {
            var input = Console.OpenStandardInput();
            foreach (char expected in "APPLY")
                if (input.ReadByte() != expected) return false;
            int end = input.ReadByte();
            return end == '\n' || (end == '\r' && input.ReadByte() == '\n');
        });
        return response.Wait(timeout) && response.Result;
    }

    internal static void ApplyUpdate(Installation app, Process parent, Action<int, string> report)
    {
        report(0, T("正在等待旧版安全退出…", "Waiting for Clip Archive to close…"));
        app.WaitForRelease(parent, 60000);
        var previous = app.RegisteredVersion();
        Version prior;
        if (!Version.TryParse(previous, out prior) || prior.Major < 1 ||
            prior >= new Version(Release) || !app.MatchesEntry(previous))
            throw new IOException(T("安装版本已变化。", "The installed version changed."));
        var original = Hash(app.Entry);
        try { Install(app, app.HasDesktop, report, previous); }
        catch
        {
            // Publish rolls back on registration or shortcut failure. Only
            // reopen the old app if it is still the exact registered binary.
            try { app.Reopen(previous, original); } catch (Exception) { }
            throw;
        }
        report(100, T("正在启动新版…", "Starting the updated app…"));
        app.Reopen(Release, Hash(Application.ExecutablePath));
    }

    static bool SetupWindow(Installation app, Process parent = null, string problem = null)
    {
        var previous = app.RegisteredVersion();
        bool upgrade = previous != null ||
            File.Exists(Path.Combine(app.Root, "0.9.0", "ready"));
        using (var window = new Form())
        {
            window.Text = Product + "  ·  v" + Release;
            window.ClientSize = new Size(562, 366);
            window.StartPosition = FormStartPosition.CenterScreen;
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.MaximizeBox = false;
            window.BackColor = Color.FromArgb(16, 18, 22);
            window.ForeColor = Color.White;
            window.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            window.Font = new Font("Microsoft YaHei UI", 9.5f);
            var mint = Color.FromArgb(100, 240, 192);
            var heading = new Label { Text = Product, Location = new Point(24, 21), AutoSize = true,
                ForeColor = mint, Font = new Font("Segoe UI", 20, FontStyle.Bold) };
            var language = new Button { Location = new Point(452, 27), Size = new Size(80, 30), FlatStyle = FlatStyle.Flat };
            var subtitle = new Label { Location = new Point(28, 77), Size = new Size(505, 85) };
            var location = new Label { Location = new Point(28, 165), Size = new Size(505, 46),
                Text = app.Entry, ForeColor = Color.Silver, AutoEllipsis = true };
            var desktop = new CheckBox { Location = new Point(31, 216), AutoSize = true, Checked = app.HasDesktop };
            var launch = new CheckBox { Location = new Point(31, 249), AutoSize = true, Checked = true };
            var status = new Label { Location = new Point(28, 216), Size = new Size(505, 27), Visible = false };
            var progress = new ProgressBar { Location = new Point(31, 252), Size = new Size(500, 10), Visible = false };
            var credit = new Label { Text = "v" + Release + "   ·   往事却寻", Location = new Point(28, 313),
                ForeColor = Color.Silver, AutoSize = true };
            var install = new Button { Location = new Point(405, 304), Size = new Size(126, 38),
                ForeColor = Color.Black, BackColor = mint, FlatStyle = FlatStyle.Flat };
            var cancel = new Button { Location = new Point(300, 304), Size = new Size(94, 38),
                DialogResult = DialogResult.Cancel, FlatStyle = FlatStyle.Flat };
            window.Controls.AddRange(new Control[] { heading, language, subtitle, location, desktop,
                launch, status, progress, credit, install, cancel });
            window.AcceptButton = install;
            window.CancelButton = cancel;
            Action translate = () => {
                language.Text = T("English", "中文");
                subtitle.Text = problem != null ? problem + "\n" + T(
                    "请先退出 Clip Archive。修复将重新验证缓存并重建程序文件，必要时联网下载。录像、收藏、导出及设置会保留。",
                    "Quit Clip Archive first. Repair verifies the cache and rebuilds runtime files, downloading only if needed. Your recordings, favorites, exports and settings stay in place.") : parent != null ? T(
                    "正在升级 Clip Archive。完成后会自动打开新版。\n你的录像、收藏、导出和设置都会保留。",
                    "Updating Clip Archive. The app will reopen automatically.\nYour recordings, favorites, exports and settings stay in place.") : previous != null ? T(
                    "请先退出 Clip Archive，直接升级即可，无需卸载。\n新版本将替换原有程序入口并复用已校验的组件。\n录像、收藏、导出和设置都会保留。",
                    "Quit Clip Archive, then upgrade without uninstalling. Setup replaces the existing launcher and reuses verified components. Your recordings, favorites, exports and settings will be kept.") : T(
                    "仅为当前用户安装，并在开始菜单创建快捷方式。\n首次安装需联网下载约 127 MB，后续更新会复用已校验的组件。\n请先退出旧版。你的录像、收藏、导出和设置都会保留。",
                    "Installs for your account and adds a Start shortcut. Setup downloads about 127 MB the first time, then reuses verified files.\nQuit any earlier version first. Your recordings, favorites, exports and settings will be kept.");
                desktop.Text = T("创建桌面快捷方式", "Create a desktop shortcut");
                launch.Text = T("安装完成后打开 Clip Archive", "Open Clip Archive after setup");
                install.Text = problem != null ? T("修复", "Repair") : upgrade ? T("升级", "Upgrade") : T("安装", "Install");
                cancel.Text = T("取消", "Cancel");
            };
            translate();
            language.Click += (s, e) => { Chinese = !Chinese; translate(); };
            bool busy = false, installed = false;
            window.FormClosing += (s, e) => e.Cancel = busy;
            install.Click += async delegate
            {
                if (busy) return;
                busy = true;
                desktop.Visible = launch.Visible = language.Enabled = install.Enabled = cancel.Enabled = false;
                progress.Visible = status.Visible = true;
                bool shortcut = desktop.Checked;
                var ui = SynchronizationContext.Current;
                try
                {
                    Action<int, string> report = (p, text) => ui.Post(_ => {
                        if (window.IsDisposed) return;
                        progress.Value = p;
                        status.Text = text;
                    }, null);
                    await Task.Run(() => {
                        if (parent == null) Install(app, shortcut, report, rebuild: problem != null);
                        else ApplyUpdate(app, parent, report);
                    });
                    installed = true;
                    if (!launch.Checked) MessageBox.Show(window, T("安装完成，可从开始菜单打开。",
                        "Installation complete. Open Clip Archive from Start."), Product);
                    busy = false;
                    window.Close();
                }
                catch (Exception ex)
                {
                    MessageBox.Show(window, ex.Message, Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    busy = progress.Visible = status.Visible = false;
                    if (parent != null) { window.Close(); return; }
                    desktop.Visible = launch.Visible = language.Enabled = install.Enabled = cancel.Enabled = true;
                }
            };
            if (parent != null)
            {
                desktop.Visible = launch.Visible = cancel.Visible = language.Visible = false;
                window.ControlBox = false;
                window.Shown += delegate { install.PerformClick(); };
            }
            window.ShowDialog();
            return installed && launch.Checked;
        }
    }

    static int Uninstall(Installation app, bool fromEntry)
    {
        // Windows cannot delete a running image. Invoke the exact same launcher
        // from a unique temporary file, never a shell or a caller-supplied path.
        if (fromEntry)
        {
            string copy = Path.Combine(Path.GetTempPath(), "clip-remove-" + Guid.NewGuid().ToString("N") + ".exe");
            File.Copy(app.Entry, copy);
            Process.Start(new ProcessStartInfo(copy, "--uninstall") {
                UseShellExecute = false, WorkingDirectory = Path.GetTempPath()
            }).Dispose();
            return 0;
        }
        if (MessageBox.Show(T(
            "卸载 Clip Archive v" + Release + " 及其快捷方式？\n\n会保留你的录像、录像库、导出、备份和设置。",
            "Uninstall Clip Archive v" + Release + " and its shortcuts?\n\nYour recordings, library, exports, backups and preferences will be kept."),
            Product, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            return 0;
        bool owner;
        using (var guard = new Mutex(false, app.SetupMutex, out owner))
        {
            if (!owner) throw new IOException(T("另一个安装程序正在运行。", "Another installer is running."));
            app.RequireIdle(true);
            app.Remove(Application.ExecutablePath);
        }
        MessageBox.Show(T("已卸载，个人数据已保留。", "Uninstalled. Your data has been kept."), Product);
        return 0;
    }

    internal static ProcessStartInfo Backend(string home, bool safeMode)
    {
        var backend = Python(home, "-B " + Script + " --desktop" + (safeMode ? " --safe-mode" : ""), true);
        backend.RedirectStandardOutput = true;
        backend.RedirectStandardInput = true;
        return backend;
    }

    static int Start(Installation app, bool browser, bool safeMode)
    {
        string home = app.Home;
        if (browser)
        {
            Process.Start(Python(home, "-B " + Script, false)).Dispose();
            return 0;
        }
        string sdk = Path.Combine(home, "desktop");
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs ev)
        {
            string name = new AssemblyName(ev.Name).Name;
            if (name == "Microsoft.Web.WebView2.WinForms" || name == "Microsoft.Web.WebView2.Core")
                return Assembly.LoadFrom(Path.Combine(sdk, name + ".dll"));
            return null;
        };
        string profile = Path.Combine(Path.GetDirectoryName(app.Root), safeMode ? "WebViewSafe" : "WebView");
        return Desktop.Run(Backend(home, safeMode), sdk, profile, safeMode);
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool prepareOnly = args.Length > 0 && args[0] == "--prepare";
        bool waitingForConsent = args.Length > 0 && args[0] == "--apply-update";
        try
        {
            if (prepareOnly) { Sandbox(args); return 0; }
            Application.EnableVisualStyles();
            if (args.Length == 1 && args[0] == "--choose-music")
            {
                using (var picker = new OpenFileDialog())
                {
                    picker.Title = T("选择本地音乐", "Select local music");
                    picker.Filter = T("音频文件", "Audio files") + "|*.wav;*.mp3;*.ogg;*.opus;*.m4a;*.aac;*.flac";
                    picker.CheckFileExists = true;
                    if (picker.ShowDialog() == DialogResult.OK)
                    {
                        byte[] bytes = Encoding.UTF8.GetBytes(picker.FileName);
                        using (var stdout = Console.OpenStandardOutput()) stdout.Write(bytes, 0, bytes.Length);
                    }
                }
                return 0;
            }
            if (args.Length == 1 && args[0] == "--choose")
            {
                using (var picker = new FolderBrowserDialog())
                {
                    picker.Description = T("选择 Medal、Outplayed 或 NVIDIA 的录像目录",
                        "Select a Medal, Outplayed or NVIDIA recording folder");
                    picker.ShowNewFolderButton = false;
                    if (picker.ShowDialog() == DialogResult.OK)
                    {
                        byte[] bytes = Encoding.UTF8.GetBytes(picker.SelectedPath);
                        using (var stdout = Console.OpenStandardOutput()) stdout.Write(bytes, 0, bytes.Length);
                    }
                }
                return 0;
            }
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrEmpty(local)) throw new IOException(T("找不到本地应用目录。", "Local app folder unavailable."));
            var app = new Installation(Path.Combine(local, "ClipArchive"),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
            bool fromEntry = String.Equals(Application.ExecutablePath, app.Entry, StringComparison.OrdinalIgnoreCase);
            if (waitingForConsent)
            {
                if (args.Length != 1 || app.OpenMutex(app.SetupMutex)) return 2;
                using (File.OpenRead(Application.ExecutablePath))
                using (var parent = app.UpdateParent())
                {
                    if (!ConfirmUpdate(120000)) return 2;
                    waitingForConsent = false;
                    return SetupWindow(app, parent) ? 0 : 1;
                }
            }
            if (args.Length == 1 && args[0] == "--uninstall") return Uninstall(app, fromEntry);
            bool browser = args.Length == 1 && args[0] == "--browser";
            bool safeMode = args.Length == 1 && args[0] == "--safe-mode";
            bool repair = args.Length == 1 && args[0] == "--repair";
            if (args.Length > 0 && !browser && !safeMode && !repair) return 2;
            app.CheckVersion();
            bool installed = app.RegisteredVersion() == Release && File.Exists(app.Entry);
            bool running = installed && app.OpenMutex(Desktop.Instance);
            if (running && (safeMode || repair)) throw new IOException(T(
                "请先在系统托盘中退出 Clip Archive，再启动安全模式或修复程序。",
                "Quit Clip Archive from the system tray before starting Safe Mode or Repair."));
            // Duplicate shortcuts must always restore the running instance.
            string issue = !installed || running ? null : repair ?
                T("重新安装当前版本的运行组件。", "Rebuild this version's runtime files.") : RuntimeIssue(app.Home);
            if (!installed || issue != null)
            {
                if (!SetupWindow(app, problem: issue)) return 0;
            }
            if (!fromEntry)
            {
                Process.Start(new ProcessStartInfo(app.Entry, browser ? "--browser" : safeMode ? "--safe-mode" : "") {
                    UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(app.Entry)
                }).Dispose();
                return 0;
            }
            if (app.OpenMutex(app.SetupMutex)) throw new IOException(T("正在安装或卸载，请稍后再试。",
                "Setup is running. Try again when it finishes."));
            // Duplicate clicks restore the desktop window. A browser service
            // may be reopened via --browser but must not get a second writer.
            app.RequireIdle(!browser && !app.OpenMutex(Desktop.Instance));
            return Start(app, browser, safeMode);
        }
        catch (Exception e)
        {
            if (waitingForConsent) return 2;
            if (prepareOnly) Console.Error.WriteLine(e.ToString());
            else MessageBox.Show(e.Message, Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
