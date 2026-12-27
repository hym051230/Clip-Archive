// Test entry point only, compiled separately from the Windows release.
// All files, including .lnk files, are under the test's temporary directory.
using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;

#if PREVIOUS_LAUNCHER
[assembly: AssemblyProduct("Clip Archive")]
[assembly: AssemblyFileVersion("1.0.0.0")]
static class PreviousLauncher
{
    static void Main() { throw new Exception("Unexpected legacy launch"); }
}
#else
// No WebView2 dependency or desktop launches in the installer integration test.
static class Desktop
{
    internal const string Instance = @"Local\ClipArchive_Desktop";
    internal static int Run(ProcessStartInfo start, string sdk, string profile)
    {
        throw new Exception("Unexpected desktop launch");
    }
}

sealed class InstallerHarness : Installation
{
    string version;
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
        Require(Launcher.Ready(Home), "test payload unavailable");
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
        Require(Launcher.Hash(source) == Launcher.Hash(Entry), "wrong executable installed");
        // The registered 1.0.0 launcher shares the fixed path and shortcuts.
        version = "1.0.0";
        var prior = Path.Combine(Root, version);
        var cache = Path.Combine(Root, Launcher.Packages()[0][2] + ".download");
        var program = Path.Combine(prior, "app", "app.py");
        File.Copy(Path.Combine(path, "Previous.exe"), Entry, true);
        string original = Launcher.Hash(Entry);
        failRegistration = true;
        Blocked(() => Publish(source, true));
        Require(version == "1.0.0" && File.Exists(menu) && !HasDesktop && Launcher.Hash(Entry) == original &&
            File.Exists(program) && File.Exists(Path.Combine(prior, "installed.txt")) && File.Exists(cache),
            "incomplete rollback");
        failRegistration = false;
        Publish(source, HasDesktop);
        Require(version == Launcher.Release && File.Exists(menu) && !HasDesktop, "desktop opt-out lost");
        bool preserve = File.Exists(Path.Combine(path, ".keep-previous"));
        Require(File.Exists(program) == preserve && File.Exists(cache), "unexpected old files or missing cache");
        Publish(source, true);
        Publish(source, HasDesktop);
        Require(version == Launcher.Release && File.Exists(menu) && HasDesktop, "upgrade failed");
        Require(Launcher.Hash(source) == Launcher.Hash(Entry), "old launcher still active");
        Blocked(() => Remove(menu));
        Remove(source);
        Require(!File.Exists(menu) && !HasDesktop && !File.Exists(Entry) && version == null,
            "entry points left behind");
    }

    [STAThread]
    static void Main()
    {
        string path = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        Require(path.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) &&
            File.Exists(Path.Combine(path, ".isolated-clip-archive-test")), "Not an isolated test directory");
        new InstallerHarness(path).Verify(path);
    }
}
#endif
