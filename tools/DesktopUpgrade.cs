// The web page can request a version, never a path, URL or command line.
// The backend and Windows installer are separate children of this desktop.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

internal static class DesktopUpgrade
{
    internal static string Target(string origin, string destination, bool clicked, string current)
    {
        string prefix = origin + "/upgrade/";
        if (!clicked || !destination.StartsWith(prefix, StringComparison.Ordinal)) return null;
        string target = destination.Substring(prefix.Length);
        if (!Regex.IsMatch(target, @"\A[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}\z")) return null;
        Version release;
        if (!Version.TryParse(target, out release) || release.ToString() != target ||
            release <= new Version(current)) return null;
        return target;
    }

    static void Send(Process process, string command)
    {
        byte[] bytes = Encoding.ASCII.GetBytes(command + "\n");
        Stream stream = process.StandardInput.BaseStream;
        stream.Write(bytes, 0, bytes.Length);
        stream.Flush();
    }

    static async Task<string> Receive(Process process)
    {
        var line = process.StandardOutput.ReadLineAsync();
        if (await Task.WhenAny(line, Task.Delay(30000)) != line)
            throw new TimeoutException();
        string answer = await line;
        if (answer == "BUSY") throw new InvalidOperationException("BUSY");
        if (String.IsNullOrEmpty(answer)) throw new IOException();
        return answer;
    }

    internal static FileStream Verify(string folder, string version, string digest, long size)
    {
        var directory = new DirectoryInfo(folder);
        if (!directory.Exists || directory.Parent == null ||
            ((directory.Attributes | directory.Parent.Attributes) & FileAttributes.ReparsePoint) != 0 ||
            !Regex.IsMatch(version, @"\A[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}\z") ||
            size <= 0 || size > 256L * 1024 * 1024)
            throw new InvalidDataException();
        string path = Path.Combine(directory.FullName, "Clip-Archive-v" + version + "-windows-x64.exe");
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException();
        // Prevent writes and replacement until the image has started.
        FileStream held = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        try
        {
            if (held.Length != size) throw new InvalidDataException();
            using (var hash = SHA256.Create())
            {
                string actual = BitConverter.ToString(hash.ComputeHash(held)).Replace("-", "").ToLowerInvariant();
                if (actual != digest) throw new InvalidDataException();
            }
            var info = FileVersionInfo.GetVersionInfo(path);
            if (info.ProductName != "Clip Archive" ||
                new Version(info.FileMajorPart, info.FileMinorPart, info.FileBuildPart).ToString() != version)
                throw new InvalidDataException();
            return held;
        }
        catch { held.Dispose(); throw; }
    }

    internal static async Task Apply(Process backend, string folder, string version)
    {
        string query = "UPGRADE " + version;
        Send(backend, query);
        string[] reply = (await Receive(backend)).Split(' ');
        long size;
        if (reply.Length != 3 || reply[0] != "PACKAGE" || !Regex.IsMatch(reply[1], @"\A[a-f0-9]{64}\z") ||
            !long.TryParse(reply[2], NumberStyles.None, CultureInfo.InvariantCulture, out size))
            throw new InvalidDataException();
        using (var held = await Task.Run(() => Verify(folder, version, reply[1], size)))
        using (var child = Process.Start(new ProcessStartInfo(held.Name, "--apply-update") {
            WorkingDirectory = folder, CreateNoWindow = true, UseShellExecute = false,
            RedirectStandardInput = true, RedirectStandardOutput = true
        }))
        using (child.StandardInput)
        {
            // Closing the input pipe without APPLY cancels an uncommitted upgrade.
            if (await Receive(child) != "READY" || child.HasExited) throw new IOException();
            Send(backend, query + " " + reply[1]);
            if (await Receive(backend) != "CLOSING") throw new IOException();
            if (!await Task.Run(() => backend.WaitForExit(30000)) || backend.ExitCode != 0)
                throw new IOException();
            Send(child, "APPLY");
        }
    }
}
