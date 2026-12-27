// No real user settings, visible windows or notification icons in this harness.
using System;
using System.IO;
using System.Windows.Forms;

sealed class TrayWindowHarness : Form
{
    protected override bool ShowWithoutActivation { get { return true; } }

    TrayWindowHarness()
    {
        ShowInTaskbar = false;
        Opacity = 0;
        StartPosition = FormStartPosition.Manual;
        Location = new System.Drawing.Point(-24000, -24000);
    }

    static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    [STAThread]
    static int Main(string[] args)
    {
        string path = Path.Combine(Environment.CurrentDirectory, "preferences.json");
        if (!path.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) ||
            !File.Exists(Path.ChangeExtension(path, "fixture"))) return 1;
        try
        {
            Require(TrayWindow.Enabled(path), "saved desktop preference missing");
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path);
                view.Show();
                view.Close();
                Require(!view.IsDisposed && !view.Visible && tray.Visible, "close did not go to tray");
                window.Restore();
                Require(view.Visible && !tray.Visible, "restore failed");
                view.WindowState = FormWindowState.Minimized;
                Require(!view.Visible && tray.Visible, "minimize failed");
                window.Restore();
                Require(view.Visible && !tray.Visible && view.WindowState == FormWindowState.Normal,
                    "restore after minimize failed");
                window.Upgrading = true;
                view.Close();
                Require(view.Visible && !view.IsDisposed, "close interrupted update");
                window.Upgrading = false;
                var shutdown = new FormClosingEventArgs(CloseReason.WindowsShutDown, false);
                view.OnFormClosing(shutdown);
                Require(!shutdown.Cancel, "must not cancel system shutdown");
                view.Close();
                window.Quit();
                Require(view.IsDisposed && !tray.Visible, "explicit quit failed");
            }
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path);
                view.Show();
                view.Close();
                window.Restore();
                File.WriteAllText(path, "{\"closeToTray\":false}");
                view.Close();
                Require(view.IsDisposed && !tray.Visible, "disabling while running failed");
            }
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                File.WriteAllText(path, "{\"closeToTray\":true}");
                var window = new TrayWindow(view, tray, path);
                view.Show();
                window.Upgrading = true;
                window.Upgrading = false;
                window.Quit();
                Require(view.IsDisposed && !tray.Visible, "upgrade handoff must exit");
            }
            foreach (var text in new[] { "{}", "{\"closeToTray\":1}", "{\"closeToTray\":\"true\"}",
                                         "{\"closeToTray\":false}", "null", "{", "invalid" })
            {
                File.WriteAllText(path, text);
                Require(!TrayWindow.Enabled(path), "accepted invalid setting: " + text);
            }
            Require(!TrayWindow.Enabled(path + ".missing"), "missing preference must default to quit");
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine(e);
            return 2;
        }
    }
}
