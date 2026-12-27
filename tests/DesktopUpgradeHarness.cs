// Real desktop transport. The child only records consent in a temporary fixture.
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
#if CHILD
[assembly: System.Reflection.AssemblyProduct("Clip Archive")]
[assembly: System.Reflection.AssemblyFileVersion("9.1.3.0")]
#endif

internal static class DesktopUpgradeHarness
{
    static int Main(string[] args)
    {
#if CHILD
        if (args.Length != 1 || args[0] != "--apply-update") return 1;
        Console.WriteLine("READY");
        Console.Out.Flush();
        if (Console.ReadLine() != "APPLY") return 2;
        File.WriteAllText("consent.txt", "APPLY");
#else
        const string origin = "http://127.0.0.1:18000";
        const string url = origin + "/upgrade/9.1.3";
        const string current = "9.1.2";
        if (DesktopUpgrade.Target(origin, url, false, current) != null) return 1;
        foreach (string bad in new[] {url + "?url=unsafe", url + "/more", url + "#other",
            origin + "/upgrade/9.1.2", origin + "/upgrade/09.1.3", "https://example.org/upgrade/9.1.3"})
            if (DesktopUpgrade.Target(origin, bad, true, current) != null) return 2;
        var version = DesktopUpgrade.Target(origin, url, true, current);
        if (version != "9.1.3") return 3;
        string folder = Path.Combine(Environment.CurrentDirectory, "updates");
        var start = new ProcessStartInfo(args[0], "-B backend.py \"" + args[1] + "\" \"" + args[2] + "\"") {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true
        };
        start.EnvironmentVariables["LOCALAPPDATA"] = Environment.CurrentDirectory;
        using (var backend = Process.Start(start))
        using (backend.StandardInput)
        {
            DesktopUpgrade.Apply(backend, folder, version).GetAwaiter().GetResult();
            if (!backend.HasExited || backend.ExitCode != 0) return 4;
        }
        string receipt = Path.Combine(folder, "consent.txt");
        for (int i = 0; i < 250 && !File.Exists(receipt); i++) Thread.Sleep(20);
        if (!File.Exists(receipt)) return 5;
#endif
        return 0;
    }
}
