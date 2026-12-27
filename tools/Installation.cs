// Windows integration is per user. Never remove the library, WebView profile,
// exports, backups, or files the installer did not own.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32;

internal class Installation
{
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ClipArchive";
    const string Product = "Clip Archive";
    readonly string startLink, desktopLink, safeLink;
    internal readonly string Entry, Root, Home;
    internal virtual string SetupMutex { get { return @"Local\ClipArchive_Setup"; } }

    internal Installation(string data, string programs, string desktop)
    {
        Entry = Path.Combine(data, Product + ".exe");
        Root = Path.Combine(data, "runtime");
        Home = Path.Combine(Root, Launcher.Release);
        startLink = LinkPath(programs);
        safeLink = String.IsNullOrEmpty(programs) ? null : Path.Combine(programs, Product + " (Safe Mode).lnk");
        desktopLink = LinkPath(desktop);
    }

    static string LinkPath(string folder)
    {
        return String.IsNullOrEmpty(folder) ? null : Path.Combine(folder, Product + ".lnk");
    }

    internal virtual string RegisteredVersion()
    {
        using (var key = Registry.CurrentUser.OpenSubKey(Key))
            return key == null ? null : key.GetValue("DisplayVersion") as string;
    }

    internal virtual void Register(string version)
    {
        if (version == null)
        {
            Registry.CurrentUser.DeleteSubKey(Key, false);
            return;
        }
        using (var key = Registry.CurrentUser.CreateSubKey(Key))
        {
            key.SetValue("DisplayName", Product);
            key.SetValue("Publisher", "往事却寻");
            key.SetValue("InstallLocation", Path.GetDirectoryName(Entry));
            key.SetValue("DisplayIcon", "\"" + Entry + "\",0");
            key.SetValue("UninstallString", "\"" + Entry + "\" --uninstall");
            key.SetValue("NoModify", 1);
            key.SetValue("NoRepair", 1);
            key.SetValue("DisplayVersion", version);
        }
    }

    internal virtual bool OpenMutex(string name)
    {
        Mutex handle;
        if (!Mutex.TryOpenExisting(name, out handle)) return false;
        handle.Dispose();
        return true;
    }

    internal void RequireIdle(bool includeCurrent)
    {
        // The browser service and an export finishing after the desktop closes
        // may still own the shared library even after the UI mutex disappears.
        bool busy = includeCurrent && OpenMutex(Desktop.Instance);
        for (int v = 5; v <= 9 && !busy; v++)
            busy = OpenMutex(@"Local\ClipArchive_Desktop_v0" + v + "0") ||
                   OpenMutex(@"Local\ClipArchive_Windows_v0" + v + "0");
        foreach (var name in new[] { "python", "pythonw" })
        foreach (var process in Process.GetProcessesByName(name))
        using (process)
        {
            if (busy) continue;
            try
            {
                string path = process.MainModule.FileName;
                busy = path.StartsWith(Root + "\\", StringComparison.OrdinalIgnoreCase) &&
                    (includeCurrent || !path.StartsWith(Home + "\\", StringComparison.OrdinalIgnoreCase));
            }
            catch (InvalidOperationException) { } // Already exited.
            catch (System.ComponentModel.Win32Exception) { } // A different user's process.
        }
        if (busy) throw new IOException(Launcher.T(
            "Clip Archive 仍在运行。请等待导出完成，从托盘退出并关闭旧版服务，再重试。",
            "Clip Archive is still running. Wait for exports to finish, quit from the tray and close the old service, then retry."));
    }

    internal void CheckVersion()
    {
        Version installed;
        if (Version.TryParse(RegisteredVersion(), out installed) && installed > new Version(Launcher.Release))
            throw new IOException(Launcher.T("已安装较新版本，请从开始菜单打开。",
                "A newer version is installed. Open Clip Archive from Start."));
    }

    [DllImport("kernel32.dll")]
    static extern IntPtr GetStdHandle(int handle);

    [DllImport("kernel32.dll")]
    static extern bool GetNamedPipeServerProcessId(IntPtr handle, out int id);

    internal bool MatchesEntry(string version)
    {
        if (version == null || RegisteredVersion() != version || !File.Exists(Entry) ||
            IsLink(Path.GetDirectoryName(Entry)) || IsLink(Entry)) return false;
        var info = FileVersionInfo.GetVersionInfo(Entry);
        return info.ProductName == Product &&
            new Version(info.FileMajorPart, info.FileMinorPart, info.FileBuildPart).ToString() == version;
    }

    // Both inherited anonymous pipes must have been created by the same
    // installed desktop process. Do not accept paths or a PID on the command line.
    internal Process UpdateParent()
    {
        int input, output;
        Version previous;
        var folder = Path.Combine(Path.GetDirectoryName(Entry), "updates");
        var expected = Path.Combine(folder, "Clip-Archive-v" + Launcher.Release + "-windows-x64.exe");
        if (!String.Equals(System.Windows.Forms.Application.ExecutablePath, expected, StringComparison.OrdinalIgnoreCase)
            || IsLink(folder) || IsLink(expected) || !Version.TryParse(RegisteredVersion(), out previous)
            || previous.Major < 1 || previous >= new Version(Launcher.Release) || !MatchesEntry(previous.ToString())
            || !GetNamedPipeServerProcessId(GetStdHandle(-10), out input)
            || !GetNamedPipeServerProcessId(GetStdHandle(-11), out output) || input != output)
            throw new IOException("Invalid update handoff.");
        var parent = Process.GetProcessById(input);
        try
        {
            if (parent.HasExited || !String.Equals(parent.MainModule.FileName, Entry, StringComparison.OrdinalIgnoreCase))
                throw new IOException("Unexpected update source.");
            return parent;
        }
        catch { parent.Dispose(); throw; }
    }

    internal void WaitForRelease(Process parent, int timeout)
    {
        var elapsed = Stopwatch.StartNew();
        if (parent.WaitForExit(timeout))
        {
            do
            {
                try
                {
                    RequireIdle(true);
                    using (File.Open(Entry, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
                    return;
                }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                Thread.Sleep(180);
            } while (elapsed.ElapsedMilliseconds < timeout);
        }
        throw new IOException(Launcher.T("旧版仍在运行或文件被占用。请稍后重试。",
            "The previous version is still running or a file is in use. Try again later."));
    }

    internal void Reopen(string version, string hash)
    {
        using (File.OpenRead(Entry))
        {
            if (!MatchesEntry(version) || Launcher.Hash(Entry) != hash)
                throw new IOException(Launcher.T("启动入口已变化，请从开始菜单打开。",
                    "The launcher changed. Open Clip Archive from Start."));
            Process.Start(new ProcessStartInfo(Entry) {
                UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(Entry)
            }).Dispose();
        }
    }

    static dynamic Shortcut(string path)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        return shell.CreateShortcut(path);
    }

    internal bool HasDesktop { get { return OwnLink(desktopLink); } }

    bool OwnLink(string path)
    {
        return File.Exists(path) && String.Equals((string)Shortcut(path).TargetPath, Entry,
            StringComparison.OrdinalIgnoreCase);
    }

    void WriteLink(string path, string arguments = "")
    {
        dynamic shortcut = Shortcut(path);
        shortcut.TargetPath = Entry;
        shortcut.Arguments = arguments;
        shortcut.WorkingDirectory = Path.GetDirectoryName(Entry);
        shortcut.Description = arguments.Length == 0 ? Product + " · 往事却寻" :
            "Clip Archive · 安全模式 / Safe Mode";
        shortcut.Save();
        if (!OwnLink(path)) throw new IOException(Launcher.T("无法创建快捷方式。", "Unable to create shortcut."));
    }

    // Each replacement is staged on the destination volume. A failed shortcut
    // or registration rolls back the other changes, including the old launcher.
    sealed class Changes : IDisposable
    {
        readonly Stack<Action> undo = new Stack<Action>();
        readonly List<string> cleanup = new List<string>();

        internal void Set(string path, Action<string> create)
        {
            if (path == null) throw new IOException(Launcher.T("找不到快捷方式目录。", "Shortcut folder unavailable."));
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            string scratch = path + "." + Guid.NewGuid().ToString("N");
            string next = scratch + Path.GetExtension(path);
            string old = scratch + ".bak";
            if (create != null)
            {
                cleanup.Add(next);
                create(next);
            }
            if (File.Exists(path))
            {
                if (create == null) File.Move(path, old);
                else File.Replace(next, path, old);
                undo.Push(() => {
                    if (File.Exists(path)) File.Replace(old, path, null);
                    else File.Move(old, path);
                });
                cleanup.Add(old);
            }
            else if (create != null)
            {
                File.Move(next, path);
                undo.Push(() => File.Delete(path));
            }
        }

        internal void Commit() { undo.Clear(); }

        public void Dispose()
        {
            while (undo.Count > 0) undo.Pop()();
            foreach (var path in cleanup)
                try { File.Delete(path); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    void Link(Changes changes, string path, bool wanted)
    {
        bool owned = OwnLink(path);
        if (!wanted && owned) changes.Set(path, null);
        if (wanted && !owned)
        {
            if (File.Exists(path))
                throw new IOException(Launcher.T("已存在同名的其他快捷方式，请先重命名。",
                    "A different shortcut already has this name. Rename it first.") + "\n" + path);
            changes.Set(path, next => WriteLink(next));
        }
    }

    // A pre-existing custom shortcut with this name is not ours to replace.
    void SafeShortcut(Changes changes, bool wanted)
    {
        if (safeLink == null) return;
        if (!File.Exists(safeLink))
        {
            if (wanted) changes.Set(safeLink, next => WriteLink(next, "--safe-mode"));
            return;
        }
        if (!wanted && OwnLink(safeLink) && (string)Shortcut(safeLink).Arguments == "--safe-mode")
            changes.Set(safeLink, null);
    }

    internal void Publish(string source, bool desktop)
    {
        CheckVersion();
        if (!Launcher.Ready(Home)) throw new IOException(Launcher.T("运行环境尚未就绪。", "Runtime is incomplete."));
        var previous = RegisteredVersion();
        Version replaced = null;
        using (var changes = new Changes())
        {
            if (!String.Equals(source, Entry, StringComparison.OrdinalIgnoreCase))
            {
                if (File.Exists(Entry))
                {
                    var info = FileVersionInfo.GetVersionInfo(Entry);
                    if (previous == null || IsLink(Entry) || info.ProductName != Product)
                        throw new IOException(Launcher.T("安装目录有同名文件。", "An unrelated file exists at the install location.") + "\n" + Entry);
                    var version = new Version(info.FileMajorPart, info.FileMinorPart, info.FileBuildPart);
                    if (version.Major >= 1 && version.ToString() == previous && version < new Version(Launcher.Release))
                        replaced = version;
                }
                changes.Set(Entry, path => File.Copy(source, path));
            }
            Link(changes, startLink, true);
            SafeShortcut(changes, true);
            Link(changes, desktopLink, desktop);
            try { Register(Launcher.Release); }
            catch { Register(previous); throw; }
            changes.Commit();
        }
        // Don't touch the previous runtime until both registration and launcher
        // replacement have committed. A failed update must keep the old app usable.
        if (replaced != null) Retire(replaced);
    }

    void Retire(Version previous)
    {
        // Only the version read from the replaced executable can name this
        // directory. An arbitrary registry value or manifest entry cannot.
        string old = Path.Combine(Root, previous.ToString());
        string marker = Path.Combine(old, "ready");
        string manifest = Path.Combine(old, "installed.txt");
        string current = Path.Combine(Home, "installed.txt");
        try
        {
            if (IsLink(Path.GetDirectoryName(Root)) || IsLink(Root) || IsLink(Home) || IsLink(old)
                || IsLink(marker) || IsLink(manifest) || IsLink(current)
                || new FileInfo(marker).Length > 64 || File.ReadAllText(marker) != previous.ToString()
                || new FileInfo(manifest).Length > 2 * 1024 * 1024) return;
            var owned = new HashSet<string>(File.ReadAllLines(manifest), StringComparer.OrdinalIgnoreCase);
            owned.IntersectWith(File.ReadAllLines(current));
            if (!owned.Contains("ready") || !owned.Contains("app\\app.py") || !owned.Contains("python.exe")) return;
            RemoveFiles(old, old, owned);
            File.Delete(manifest);
            if (!Directory.EnumerateFileSystemEntries(old).Any()) Directory.Delete(old);
        }
        // A locked file or an inaccessible old runtime should not turn a
        // committed upgrade into a failed installation.
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    internal void Remove(string source)
    {
        if (RegisteredVersion() != Launcher.Release || !File.Exists(Entry) ||
            Launcher.Hash(source) != Launcher.Hash(Entry))
            throw new IOException(Launcher.T("请在 Windows「已安装的应用」中卸载当前版本。",
                "Uninstall the current version from Windows Installed apps."));
        using (var changes = new Changes())
        {
            Link(changes, startLink, false);
            SafeShortcut(changes, false);
            Link(changes, desktopLink, false);
            changes.Set(Entry, null);
            RemoveRuntime();
            Register(null);
            changes.Commit();
        }
    }

    void RemoveRuntime()
    {
        // Match existing files against the manifest, never treat manifest
        // content as deletion paths. Leave user additions and junctions alone.
        string manifest = Path.Combine(Home, "installed.txt");
        if (File.Exists(manifest) && !IsLink(Root) && !IsLink(Home) && !IsLink(manifest))
        {
            var files = new HashSet<string>(File.ReadAllLines(manifest), StringComparer.OrdinalIgnoreCase);
            RemoveFiles(Home, Home, files);
            foreach (var item in Launcher.Packages())
                File.Delete(Path.Combine(Root, item[2] + ".download"));
            File.Delete(manifest);
            if (!Directory.EnumerateFileSystemEntries(Home).Any()) Directory.Delete(Home);
        }
    }

    static bool IsLink(string path)
    {
        return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
    }

    static void RemoveFiles(string home, string folder, HashSet<string> files)
    {
        foreach (var path in Directory.GetFiles(folder))
            if (files.Contains(path.Substring(home.Length + 1)) && !IsLink(path)) File.Delete(path);
        foreach (var child in Directory.GetDirectories(folder))
        {
            string prefix = child.Substring(home.Length + 1) + "\\";
            if (IsLink(child) || !files.Any(file => file.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))) continue;
            RemoveFiles(home, child, files);
            if (!Directory.EnumerateFileSystemEntries(child).Any()) Directory.Delete(child);
        }
    }
}
