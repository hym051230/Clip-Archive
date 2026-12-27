// Clip Archive for Windows. This launcher can only install the pinned resources
// embedded at build time. It never accepts a remote manifest or an install URL.
using System;
using System.Diagnostics;
using System.Drawing;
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
[assembly: AssemblyVersion("0.5.0.0")]
[assembly: AssemblyFileVersion("0.5.0.0")]

internal static class Launcher
{
    const string Product = "Clip Archive";
    static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "ClipArchive", "runtime");
    static readonly string Home = Path.Combine(Root, "0.5.0");
    static readonly string Script = Path.Combine("app", "app.py");
    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    static bool Ready()
    {
        return File.Exists(Path.Combine(Home, "ready")) &&
            File.Exists(Path.Combine(Home, "desktop", "WebView2Loader.dll")) &&
            File.Exists(Path.Combine(Home, "pythonw.exe")) &&
            File.Exists(Path.Combine(Home, Script));
    }

    static string Hash(string path)
    {
        using (var sha = SHA256.Create())
        using (var file = File.OpenRead(path))
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
    }

    // A verified download can be reused if a later step fails.
    static string Fetch(string[] item, Action<long> report)
    {
        string digest = item[2];
        var url = new Uri(item[3]);
        long expected = long.Parse(item[1]);
        if (url.Scheme != "https" || (url.Host != "www.python.org" && url.Host != "files.pythonhosted.org"))
            throw new InvalidDataException("下载地址无效。");
        string dest = Path.Combine(Root, digest + ".download");
        if (File.Exists(dest) && Hash(dest) == digest)
        {
            report(expected);
            return dest;
        }
        var request = WebRequest.CreateHttp(url);
        request.Timeout = 60000;
        request.ReadWriteTimeout = 60000;
        request.UserAgent = "ClipArchive/0.5.0";
        request.AllowAutoRedirect = false;
        using (var response = (HttpWebResponse)request.GetResponse())
        using (var stream = response.GetResponseStream())
        using (var writer = new FileStream(dest, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            if (response.StatusCode != HttpStatusCode.OK)
                throw new IOException("下载服务暂不可用。");
            byte[] buf = new byte[131072];
            int n;
            long count = 0, last = 0;
            while ((n = stream.Read(buf, 0, buf.Length)) > 0)
            {
                count += n;
                if (count > expected) throw new InvalidDataException("下载大小异常。");
                writer.Write(buf, 0, n);
                if (count - last >= 262144 || count == expected)
                {
                    report(count);
                    last = count;
                }
            }
            if (count != expected) throw new IOException("下载不完整，请重新打开启动器。");
        }
        if (!String.Equals(Hash(dest), digest, StringComparison.Ordinal))
            throw new InvalidDataException("SHA-256 校验未通过，已停止安装。");
        return dest;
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

    static void CheckRuntime(string path)
    {
        string check = "-B -c \"import app, imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_version())\"";
        var start = Python(path, check, true);
        start.RedirectStandardError = true;
        start.RedirectStandardOutput = true;
        using (var child = Process.Start(start))
        {
            var errors = child.StandardError.ReadToEndAsync();
            var output = child.StandardOutput.ReadToEndAsync();
            if (!child.WaitForExit(90000))
            {
                child.Kill();
                throw new IOException("运行环境检查超时。");
            }
            if (child.ExitCode != 0 || String.IsNullOrWhiteSpace(output.Result))
                throw new IOException("无法加载运行环境。\n" + errors.Result);
        }
    }

    static void Prepare(Action<int, string> report)
    {
        using (var mutex = new Mutex(false, @"Local\ClipArchive_Windows_v050"))
        {
            try
            {
                if (!mutex.WaitOne(0)) throw new IOException("另一个启动器正在准备 Clip Archive。");
            }
            catch (AbandonedMutexException) { /* Interrupted setup. */ }
            try
            {
                if (Ready()) return;
                Directory.CreateDirectory(Root);
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
                string[][] items;
                using (var input = new StreamReader(Resource("windows.lock")))
                    items = input.ReadToEnd().Split(new[] {'\r','\n'}, StringSplitOptions.RemoveEmptyEntries)
                        .Select(line => line.Split(' ')).ToArray();
                string stage = Path.Combine(Root, "install-" + Guid.NewGuid().ToString("N").Substring(0, 12));
                Directory.CreateDirectory(stage);
                try
                {
                    long total = items.Sum(item => long.Parse(item[1]));
                    long offset = 0;
                    foreach (var item in items)
                    {
                        string label = item[0].Replace("/", " ");
                        report((int)(offset * 95 / total), "正在连接  ·  " + label);
                        string file = Fetch(item, n => report((int)((offset + n) * 95 / total),
                            String.Format("{0}    {1:0.0} / {2:0.0} MB", label, (offset+n)/1e6, total/1e6)));
                        offset += long.Parse(item[1]);
                        report((int)(offset * 95 / total), "正在解压  ·  " + label);
                        string dest = item[0].StartsWith("Python/") ? stage : Path.Combine(stage, "packages");
                        ZipFile.ExtractToDirectory(file, dest);
                    }
                    File.WriteAllText(Path.Combine(stage, "python314._pth"),
                        "python314.zip\r\n.\r\npackages\r\napp\r\n", Encoding.ASCII);
                    using (var zip = new ZipArchive(Resource("app.zip"), ZipArchiveMode.Read))
                        zip.ExtractToDirectory(Path.Combine(stage, "app"));
                    using (var zip = new ZipArchive(Resource("desktop.zip"), ZipArchiveMode.Read))
                        zip.ExtractToDirectory(Path.Combine(stage, "desktop"));
                    report(97, "正在检查视频解码与导出功能…");
                    CheckRuntime(stage);
                    File.WriteAllText(Path.Combine(stage, "ready"), "0.5.0");
                    // Preserve any incomplete prior directory. Never touch the library or exports.
                    if (Directory.Exists(Home))
                        Directory.Move(Home, Home + ".old-" + Guid.NewGuid().ToString("N").Substring(0, 8));
                    Directory.Move(stage, Home);
                    foreach (var item in items)
                        try { File.Delete(Path.Combine(Root, item[2] + ".download")); } catch (IOException) { }
                    report(100, "准备完成");
                }
                finally
                {
                    if (Directory.Exists(stage))
                        try { Directory.Delete(stage, true); } catch (IOException) { }
                }
            }
            finally { mutex.ReleaseMutex(); }
        }
    }

    static void SetupWindow()
    {
        using (var window = new Form())
        {
            window.Text = Product;
            window.ClientSize = new Size(480, 224);
            window.StartPosition = FormStartPosition.CenterScreen;
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.MaximizeBox = false;
            window.BackColor = Color.FromArgb(16, 18, 22);
            window.ForeColor = Color.White;
            window.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            window.Font = new Font("Microsoft YaHei UI", 9.5f);
            var heading = new Label { Text = Product, Location = new Point(25, 23), AutoSize = true,
                ForeColor = Color.FromArgb(100, 240, 192), Font = new Font("Segoe UI", 20, FontStyle.Bold) };
            var subtitle = new Label { Text = "首次启动将下载并校验运行环境，完成后自动打开录像库。",
                Location = new Point(28, 78), AutoSize = true };
            var status = new Label { Text = "准备中…", Location = new Point(28, 113), AutoSize = true };
            var progress = new ProgressBar { Location = new Point(30, 144), Size = new Size(420, 10) };
            var credit = new Label { Text = "v0.5.0   ·   开发者  往事却寻", Location = new Point(28, 178),
                ForeColor = Color.Silver, AutoSize = true };
            window.Controls.AddRange(new Control[] { heading, subtitle, status, progress, credit });
            Exception failure = null;
            window.Shown += async delegate
            {
                var ui = SynchronizationContext.Current;
                try
                {
                    await Task.Run(() => Prepare((p, text) => ui.Post(_ => {
                        if (window.IsDisposed) return;
                        progress.Value = p;
                        status.Text = text;
                    }, null)));
                }
                catch (Exception e) { failure = e; }
                if (!window.IsDisposed) window.Close();
            };
            window.ShowDialog();
            if (failure != null) throw failure;
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool prepareOnly = args.Length == 1 && args[0] == "--prepare";
        try
        {
            Application.EnableVisualStyles();
            if (args.Length == 1 && args[0] == "--choose-music")
            {
                using (var picker = new OpenFileDialog())
                {
                    picker.Title = "选择本地音乐";
                    picker.Filter = "音频文件|*.wav;*.mp3;*.ogg;*.opus;*.m4a;*.aac;*.flac";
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
                    picker.Description = "选择 Medal 或 Outplayed 的录像目录";
                    picker.ShowNewFolderButton = false;
                    if (picker.ShowDialog() == DialogResult.OK)
                    {
                        byte[] bytes = Encoding.UTF8.GetBytes(picker.SelectedPath);
                        using (var stdout = Console.OpenStandardOutput()) stdout.Write(bytes, 0, bytes.Length);
                    }
                }
                return 0;
            }
            if (prepareOnly)
            {
                Prepare((p, text) => { });
                CheckRuntime(Home);
                return 0;
            }
            if (!Ready()) SetupWindow();
            if (!Ready()) return 1;
            if (args.Length == 1 && args[0] == "--browser")
            {
                Process.Start(Python(Home, "-B " + Script, false));
                return 0;
            }
            string sdk = Path.Combine(Home, "desktop");
            AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs ev)
            {
                string name = new AssemblyName(ev.Name).Name;
                if (name == "Microsoft.Web.WebView2.WinForms" || name == "Microsoft.Web.WebView2.Core")
                    return Assembly.LoadFrom(Path.Combine(sdk, name + ".dll"));
                return null;
            };
            var backend = Python(Home, "-B " + Script + " --desktop", true);
            backend.RedirectStandardOutput = true;
            backend.RedirectStandardInput = true;
            return Desktop.Run(backend, sdk, Path.Combine(Path.GetDirectoryName(Root), "WebView"));
        }
        catch (Exception e)
        {
            if (prepareOnly) Console.Error.WriteLine(e.ToString());
            else MessageBox.Show(e.Message + "\n\n请检查网络连接及磁盘空间，重新打开启动器可重试。",
                Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
