// WinForms reports both the title-bar X and Form.Close() as UserClosing.
// An intentional quit, updater handoff or startup failure must always exit.
using System;
using System.IO;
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
    FormWindowState previous = FormWindowState.Normal;

    internal bool Upgrading { get; set; }

    internal TrayWindow(Form window, NotifyIcon tray, string preferences)
    {
        this.window = window;
        this.tray = tray;
        this.preferences = preferences;
        tray.DoubleClick += (s, e) => Restore();
        window.Resize += (s, e) => {
            if (window.WindowState == FormWindowState.Minimized) Hide();
            else previous = window.WindowState;
        };
        window.FormClosing += Closing;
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

    internal void Restore()
    {
        if (exiting || window.IsDisposed) return;
        if (window.WindowState == FormWindowState.Minimized) window.WindowState = previous;
        window.Show();
        tray.Visible = false;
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
