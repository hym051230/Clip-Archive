// Test entry point only, compiled separately from the Windows release.
// All files, including .lnk files, are under the test's temporary directory.
using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;

#if PREVIOUS_LAUNCHER
[assembly: AssemblyProduct("Clip Archive")]
[assembly: AssemblyFileVersion("2.2.4.0")]
static class PreviousLauncher
{
    static int Main(string[] args)
    {
        if (args.Length == 3 && args[0] == "-B" && args[1] == "-c")
        {
            Console.WriteLine("test runtime");
            return 0;
        }
        string data = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string test = Path.GetDirectoryName(data);
        if (!data.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase)
            || !File.Exists(Path.Combine(test, ".isolated-clip-archive-test"))) return 10;
        if (args.Length == 0)
        {
            File.WriteAllText(Path.Combine(data, "reopened"), "previous");
            return 0;
        }
        string exe = Directory.GetFiles(Path.Combine(data, "updates"), "Clip-Archive-*.exe")[0];
        var start = new ProcessStartInfo(exe, "--apply-update") {
            UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true,
            CreateNoWindow = true, WorkingDirectory = test
        };
        using (var child = Process.Start(start))
        {
            string message = child.StandardOutput.ReadLine();
            if (message != "READY")
                return args[0] == "deny" && child.WaitForExit(5000) && child.ExitCode == 2 ? 0 : 11;
            if (args[0] != "eof" && args[0] != "timeout")
            {
                string command = args[0] == "invalid" ? "SKIP\n" : args[0] == "partial" ? "APPLY" : "APPLY\n";
                byte[] bytes = System.Text.Encoding.ASCII.GetBytes(command);
                child.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                child.StandardInput.BaseStream.Flush();
            }
            if (args[0] != "timeout") child.StandardInput.Close();
            if (args[0] == "apply") return 0;
            return child.WaitForExit(5000) && child.ExitCode == 2 ? 0 : 12;
        }
    }
}
#else
// No WebView2 dependency or desktop launches in the installer integration test.
static class Desktop
{
    internal const string Instance = @"Local\ClipArchive_Desktop";
    internal static int Run(ProcessStartInfo start, string sdk, string profile, bool safeMode)
    {
        throw new Exception("Unexpected desktop launch");
    }
}

sealed class InstallerHarness : Installation
{
    string version;
    readonly string testMutex = @"Local\ClipArchive_Test_" + Guid.NewGuid().ToString("N");
    internal override string SetupMutex { get { return testMutex; } }
    bool failRegistration, legacyRunning, desktopRunning;
    internal override string RegisteredVersion() { return version; }
    internal override void Register(string value)
    {
        version = value;
        if (failRegistration && value == Launcher.Release) throw new IOException("Simulated HKCU failure");
    }

    internal override bool OpenMutex(string name)
    {
        return (legacyRunning && name == @"Local\ClipArchive_Desktop_v090") ||
            (desktopRunning && name == Desktop.Instance);
    }

    InstallerHarness(string path)
        : base(Path.Combine(path, "ClipArchive"), Path.Combine(path, "Start"), Path.Combine(path, "Desktop")) { }

    static void Require(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    static void Blocked(Action operation)
    {
        try { operation(); }
        catch (IOException) { return; }
        throw new Exception("Operation should have been blocked");
    }

    void Verify(string path)
    {
        var source = Assembly.GetExecutingAssembly().Location;
        var menu = Path.Combine(path, "Start", "Clip Archive.lnk");
        var safe = Path.Combine(path, "Start", "Clip Archive (Safe Mode).lnk");
        Require(Launcher.Ready(Home), "test payload unavailable");
        Require(Launcher.Backend(Home, true).Arguments == @"-B app\app.py --desktop --safe-mode" &&
                Launcher.Backend(Home, false).Arguments == @"-B app\app.py --desktop", "wrong backend arguments");
        CheckIntegrity(path);
        legacyRunning = true;
        Blocked(() => RequireIdle(true));
        Blocked(() => RequireIdle(false));
        legacyRunning = false;
        desktopRunning = true;
        Blocked(() => RequireIdle(true));
        desktopRunning = false;
        RequireIdle(true);
        version = "99.0.0";
        Blocked(CheckVersion);
        version = null;

        // Upgrade the old portable release, with no existing registration.
        Publish(source, false);
        Require(File.Exists(menu) && !HasDesktop && version == Launcher.Release, "Start-only install failed");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        dynamic shortcut = shell.CreateShortcut(safe);
        Require(File.Exists(safe) && (string)shortcut.TargetPath == Entry &&
            (string)shortcut.Arguments == "--safe-mode", "Safe Mode shortcut missing");
        Require(Launcher.Hash(source) == Launcher.Hash(Entry), "wrong executable installed");
        // The registered 2.2.4 launcher already has a Safe Mode link and inventory.
        version = "2.2.4";
        var prior = Path.Combine(Root, version);
        string previousInventory = Launcher.Hash(Path.Combine(prior, "integrity.tsv"));
        string previousShortcut = Launcher.Hash(safe);
        var cache = Path.Combine(Root, Launcher.Packages()[0][2] + ".download");
        var program = Path.Combine(prior, "app", "app.py");
        File.Copy(Path.Combine(path, "Previous.exe"), Entry, true);
        string original = Launcher.Hash(Entry);
        failRegistration = true;
        Blocked(() => Publish(source, true));
        Require(version == "2.2.4" && File.Exists(menu) && !HasDesktop && Launcher.Hash(Entry) == original &&
            Launcher.Hash(safe) == previousShortcut && Launcher.Hash(Path.Combine(prior, "integrity.tsv")) == previousInventory &&
            File.Exists(program) && File.Exists(Path.Combine(prior, "installed.txt")) && File.Exists(cache),
            "incomplete rollback");
        failRegistration = false;
        Publish(source, HasDesktop);
        Require(version == Launcher.Release && File.Exists(menu) && !HasDesktop, "desktop opt-out lost");
        Require(Launcher.Hash(safe) == previousShortcut && Launcher.Ready(Home),
            "existing Safe Mode link or new inventory damaged on upgrade");
        bool preserve = File.Exists(Path.Combine(path, ".keep-previous"));
        Require(File.Exists(program) == preserve && File.Exists(cache), "unexpected old files or missing cache");
        Publish(source, true);
        Publish(source, HasDesktop);
        Require(version == Launcher.Release && File.Exists(menu) && HasDesktop, "upgrade failed");
        Require(Launcher.Hash(source) == Launcher.Hash(Entry), "old launcher still active");
        Blocked(() => Remove(menu));
        File.AppendAllText(Path.Combine(Home, "installed.txt"), "\n..\\..\\library.db");
        Remove(source);
        Require(!File.Exists(menu) && !File.Exists(safe) && !HasDesktop && !File.Exists(Entry) && version == null,
            "entry points left behind");
    }

    void CheckIntegrity(string path)
    {
        string script = Path.Combine(Home, "app", "app.py");
        var stamp = File.GetLastWriteTimeUtc(script);
        var original = File.ReadAllBytes(script);
        var altered = (byte[])original.Clone();
        altered[0] ^= 1;
        File.WriteAllBytes(script, altered);
        File.SetLastWriteTimeUtc(script, stamp);
        Require(!Launcher.Ready(Home), "same-size app damage went undetected");
        File.Delete(script);
        Require(!Launcher.Ready(Home), "missing app accepted");
        File.WriteAllBytes(script, original);
        string inventory = Path.Combine(Home, "integrity.tsv");
        byte[] rows = File.ReadAllBytes(inventory);
        File.WriteAllText(inventory, "..\\outside\t1\t1\tbroken");
        Require(!Launcher.Ready(Home), "corrupt inventory accepted");
        File.WriteAllBytes(inventory, rows);
        Require(Launcher.Ready(Home), "repaired app rejected");
        Blocked(() => Launcher.ActivateWithRollback(Path.Combine(path, "missing-stage"), Home));
        Require(Launcher.Ready(Home), "failed activation did not restore previous runtime");
    }

    [STAThread]
    static int Main(string[] args)
    {
        string path = Environment.CurrentDirectory;
        if (args.Length == 0 && Path.GetFileName(path) == "ClipArchive" &&
            path.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) &&
            File.Exists(Path.Combine(Path.GetDirectoryName(path), ".isolated-clip-archive-test")))
        {
            File.WriteAllText(Path.Combine(path, "reopened"), Launcher.Release);
            return 0;
        }
        Require(path.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) &&
            File.Exists(Path.Combine(path, ".isolated-clip-archive-test")), "Not an isolated test directory");
        var harness = new InstallerHarness(path);
        if (args.Length == 1 && args[0] == "test-repair")
        {
            Launcher.Prepare(harness.Root, (p, text) => { });
            Require(Launcher.Ready(harness.Home), "freshly staged runtime failed validation");
            string page = Path.Combine(harness.Home, "app", "web", "index.html");
            File.Delete(page);
            Require(!Launcher.Ready(harness.Home), "missing web content accepted");
            Launcher.Prepare(harness.Root, (p, text) => { });
            Require(Launcher.Ready(harness.Home) && File.ReadAllText(page) == "fixture",
                    "repair failed to replace missing web content");
            return 0;
        }
        if (args.Length == 1 && args[0] == "--apply-update")
        {
            harness.version = File.ReadAllText(Path.Combine(path, "registered"));
            harness.failRegistration = File.Exists(Path.Combine(path, "fail"));
            bool approved = false;
            try
            {
                using (var parent = harness.UpdateParent())
                {
                    if (!Launcher.ConfirmUpdate(1500)) return 2;
                    approved = true;
                    Launcher.ApplyUpdate(harness, parent, (percent, status) => { });
                    File.WriteAllText(Path.Combine(path, "result"), "ok");
                    return 0;
                }
            }
            catch (Exception ex)
            {
                if (!approved) return 2;
                File.WriteAllText(Path.Combine(path, "result"), ex.ToString());
                return 1;
            }
        }
        harness.Verify(path);
        return 0;
    }
}
#endif
