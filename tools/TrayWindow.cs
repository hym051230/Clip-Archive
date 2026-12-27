// WinForms reports both the title-bar X and Form.Close() as UserClosing.
// An intentional quit, updater handoff or startup failure must always exit.
using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Windows.Forms;
using System.Xml;

internal sealed class TrayWindow
{
    [DataContract]
    sealed class Settings
    {
        [DataMember(Name = "closeToTray")]
        public object CloseToTray { get; set; }
    }

    readonly Form window;
    readonly NotifyIcon tray;
    readonly string preferences;
    bool exiting;
    bool restoring;
    FormWindowState previous = FormWindowState.Normal;
    Rectangle normalBounds;

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr handle);

    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr handle, int command);

    internal bool Upgrading { get; set; }

    internal TrayWindow(Form window, NotifyIcon tray, string preferences)
    {
        this.window = window;
        this.tray = tray;
        this.preferences = preferences;
        tray.DoubleClick += (s, e) => Restore();
        window.Shown += (s, e) => RememberPlacement();
        window.LocationChanged += (s, e) => RememberPlacement();
        window.Resize += (s, e) => {
            if (restoring || exiting) return;
            if (window.WindowState != FormWindowState.Minimized) { RememberPlacement(); return; }
            // WM_SIZE can arrive before Windows finishes minimizing. Hiding
            // inside that message can leave the HWND at (-32000, -32000).
            if (window.IsHandleCreated) window.BeginInvoke((Action)delegate {
                if (!exiting && !window.IsDisposed && window.WindowState == FormWindowState.Minimized)
                    Hide();
            });
        };
        window.FormClosing += Closing;
    }

    static bool OnScreen(Rectangle bounds)
    {
        foreach (var screen in Screen.AllScreens)
        {
            var visible = Rectangle.Intersect(bounds, screen.WorkingArea);
            if (visible.Width >= 80 && visible.Height >= 40) return true;
        }
        return false;
    }

    void RememberPlacement()
    {
        if (exiting || restoring || !window.Visible || window.WindowState == FormWindowState.Minimized ||
            IsIconic(window.Handle) || !OnScreen(window.Bounds)) return;
        previous = window.WindowState;
        if (previous == FormWindowState.Normal) normalBounds = window.Bounds;
    }

    Rectangle RecoveryBounds()
    {
        if (OnScreen(normalBounds)) return normalBounds;
        // A formerly connected monitor may be gone.
        var area = Screen.FromRectangle(normalBounds).WorkingArea;
        return Centered(area, normalBounds.Size);
    }

    static Rectangle Centered(Rectangle area, Size size)
    {
        int width = Math.Min(area.Width, size.IsEmpty ? 1480 : size.Width);
        int height = Math.Min(area.Height, size.IsEmpty ? 960 : size.Height);
        return new Rectangle(area.X + (area.Width - width) / 2, area.Y + (area.Height - height) / 2,
                             width, height);
    }

    // Read only on a close request. Python atomically replaces this file, so
    // setting changes take effect without polling, IPC or an app restart.
    internal static bool Enabled(string path)
    {
        try
        {
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            {
                if (file.Length == 0 || file.Length > 65536) return false;
                var reader = new DataContractJsonSerializer(typeof(Settings));
                var settings = reader.ReadObject(file) as Settings;
                return settings != null && settings.CloseToTray is bool && (bool)settings.CloseToTray;
            }
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
        catch (SerializationException) { return false; }
        catch (XmlException) { return false; }
    }

    void Closing(object sender, FormClosingEventArgs e)
    {
        if (exiting || e.CloseReason != CloseReason.UserClosing) return;
        if (Upgrading) { e.Cancel = true; return; }
        if (!Enabled(preferences)) return;
        e.Cancel = true;
        Hide();
    }

    void Hide()
    {
        tray.Visible = true;
        window.Hide();
    }

    internal void Restore(bool resetPosition = false)
    {
        if (exiting || restoring || window.IsDisposed) return;
        restoring = true;
        try
        {
            window.Show();
            // WinForms and the native window may disagree after Hide().
            const int SW_RESTORE = 9;
            if (IsIconic(window.Handle)) ShowWindow(window.Handle, SW_RESTORE);
            if (resetPosition || window.WindowState == FormWindowState.Minimized || !OnScreen(window.Bounds))
            {
                window.WindowState = FormWindowState.Normal;
                window.Bounds = resetPosition ? Centered(Screen.PrimaryScreen.WorkingArea, Size.Empty) : RecoveryBounds();
            }
            if (!resetPosition && previous == FormWindowState.Maximized) window.WindowState = previous;
            tray.Visible = false;
        }
        finally { restoring = false; }
        RememberPlacement();
        window.BringToFront();
        window.Activate();
    }

    internal void Quit()
    {
        if (Upgrading || exiting || window.IsDisposed) return;
        exiting = true;
        tray.Visible = false;
        window.Close();
    }
}
