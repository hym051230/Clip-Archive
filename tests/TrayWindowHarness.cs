// No real user settings, visible windows or notification icons in this harness.
using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

sealed class TrayWindowHarness : Form
{
    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr hwnd, int message, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr hwnd);

    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr hwnd, out Rect edges);

    // Keep the fixture out of the foreground without changing Form.Show's
    // restore path. An unconditional ShowWithoutActivation masks this bug.
    bool nativeRestore;
    protected override bool ShowWithoutActivation { get { return !nativeRestore; } }
    protected override CreateParams CreateParams
    {
        get
        {
            const int WS_EX_NOACTIVATE = 0x08000000;
            var parameters = base.CreateParams;
            parameters.ExStyle |= WS_EX_NOACTIVATE;
            return parameters;
        }
    }

    TrayWindowHarness()
    {
        ShowInTaskbar = false;
        Opacity = 0;
        StartPosition = FormStartPosition.Manual;
        MinimumSize = new Size(320, 220);
        var area = Screen.PrimaryScreen.WorkingArea;
        Bounds = new Rectangle(area.X + 20, area.Y + 20,
            Math.Min(640, area.Width - 40), Math.Min(420, area.Height - 40));
    }

    static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    void MinimizeToTray(NotifyIcon tray)
    {
        // A native minimize sends WM_SIZE while Windows is still moving the HWND.
        const int WM_SYSCOMMAND = 0x112, SC_MINIMIZE = 0xf020;
        SendMessage(Handle, WM_SYSCOMMAND, new IntPtr(SC_MINIMIZE), IntPtr.Zero);
        Application.DoEvents();
        Require(!Visible && tray.Visible, "minimize failed");
        nativeRestore = true;
    }

    Rectangle NativeBounds()
    {
        Rect edges;
        Require(GetWindowRect(Handle, out edges), "window lost its handle");
        return Rectangle.FromLTRB(edges.Left, edges.Top, edges.Right, edges.Bottom);
    }

    void CheckRestored(NotifyIcon tray, FormWindowState expected, string scenario)
    {
        Application.DoEvents();
        var bounds = NativeBounds();
        Require(Visible && !tray.Visible && WindowState == expected && !IsIconic(Handle) &&
            Screen.FromRectangle(bounds).WorkingArea.IntersectsWith(bounds),
            scenario + " failed to restore: " + WindowState + " " + bounds);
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
                Application.DoEvents();
                var initial = view.NativeBounds();
                // The title-bar X uses SC_CLOSE. A standalone WM_CLOSE can
                // instead be reported as TaskManagerClosing by WinForms.
                const int WM_SYSCOMMAND = 0x112, SC_CLOSE = 0xf060;
                SendMessage(view.Handle, WM_SYSCOMMAND, new IntPtr(SC_CLOSE), IntPtr.Zero);
                Application.DoEvents();
                Require(!view.IsDisposed && !view.Visible && tray.Visible, "close did not go to tray");
                window.Restore();
                Require(view.Visible && !tray.Visible, "restore failed");
                view.MinimizeToTray(tray);
                window.Restore();
                view.CheckRestored(tray, FormWindowState.Normal, "native minimize");
                Require(initial == view.NativeBounds(), "lost size or position on restore");
                window.Restore();
                view.CheckRestored(tray, FormWindowState.Normal, "duplicate open");
                // The shortcut can be clicked before the queued Hide runs.
                view.WindowState = FormWindowState.Minimized;
                window.Restore();
                view.CheckRestored(tray, FormWindowState.Normal, "immediate restore");
                Require(initial == view.NativeBounds(), "rapid restore lost original bounds");
                view.WindowState = FormWindowState.Maximized;
                Application.DoEvents();
                view.MinimizeToTray(tray);
                window.Restore();
                view.CheckRestored(tray, FormWindowState.Maximized, "maximized");
                view.WindowState = FormWindowState.Normal;
                Application.DoEvents();
                Require(initial == view.NativeBounds(), "maximize lost original bounds");
                view.Location = new Point(-32000, -32000);
                Application.DoEvents();
                Require(view.NativeBounds().X < -30000, "off-screen fixture failed");
                window.Restore();
                view.CheckRestored(tray, FormWindowState.Normal, "offscreen");
                Require(initial == view.NativeBounds(), "offscreen recovery lost original bounds");
                view.WindowState = FormWindowState.Maximized;
                view.MinimizeToTray(tray);
                window.Restore(true);
                view.CheckRestored(tray, FormWindowState.Normal, "reset window position");
                var centered = view.NativeBounds();
                var area = Screen.PrimaryScreen.WorkingArea;
                Require(centered.Width == Math.Min(area.Width, 1480) && centered.Height == Math.Min(area.Height, 960) &&
                    centered.X == area.X + (area.Width - centered.Width) / 2 &&
                    centered.Y == area.Y + (area.Height - centered.Height) / 2, "manual reset not centered");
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
            string placement = Path.Combine(Environment.CurrentDirectory, "desktop-window.json");
            Rectangle saved;
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path);
                view.Show();
                var area = Screen.PrimaryScreen.WorkingArea;
                view.Bounds = new Rectangle(area.X + 30, area.Y + 30,
                    Math.Min(620, area.Width - 60), Math.Min(398, area.Height - 60));
                Application.DoEvents();
                saved = view.NativeBounds();
                view.WindowState = FormWindowState.Maximized;
                Application.DoEvents();
                view.MinimizeToTray(tray);
                window.Quit();
            }
            string original = File.ReadAllText(placement);
            Require(!original.Contains("-32000"), "minimized HWND coordinates escaped");
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path, true);
                view.Show();
                Application.DoEvents();
                Require(view.WindowState == FormWindowState.Normal && view.NativeBounds() != saved,
                        "safe mode used ordinary placement");
                window.Quit();
                Require(original == File.ReadAllText(placement), "safe mode replaced ordinary placement");
            }
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path);
                view.Show();
                view.CheckRestored(tray, FormWindowState.Maximized, "relaunch maximized");
                view.WindowState = FormWindowState.Normal;
                Application.DoEvents();
                Require(view.NativeBounds() == saved, "maximized relaunch lost restore rectangle");
                window.Quit();
            }
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                var window = new TrayWindow(view, tray, path);
                view.Show();
                view.CheckRestored(tray, FormWindowState.Normal, "relaunch normal");
                Require(view.NativeBounds() == saved, "normal relaunch lost saved rectangle");
                window.Quit();
            }
            foreach (string malformed in new[] {
                "{", "null", "{\"X\":99}", new string('x', 2100),
                "{\"X\":9999999999999999999,\"Y\":40,\"Width\":410,\"Height\":210,\"Maximized\":true}",
                "{\"X\":40,\"Y\":40,\"Width\":-1,\"Height\":210,\"Maximized\":true}" })
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                File.WriteAllText(placement, malformed);
                var initial = view.Bounds;
                var window = new TrayWindow(view, tray, path);
                Require(view.WindowState == FormWindowState.Normal && view.Bounds == initial,
                        "bad placement must use defaults");
            }
            using (var view = new TrayWindowHarness())
            using (var tray = new NotifyIcon())
            {
                File.WriteAllText(placement,
                    "{\"X\":-32000,\"Y\":-32000,\"Width\":60000,\"Height\":60000,\"Maximized\":false}");
                var window = new TrayWindow(view, tray, path);
                var bounds = view.Bounds;
                Require(Screen.FromRectangle(bounds).WorkingArea.Contains(bounds),
                        "oversized rectangle did not fit connected screen");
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
