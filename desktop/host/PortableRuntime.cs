// Shared by the .NET Framework host and the isolated relocation check.
// The manifest supplies a version, never an arbitrary executable path.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;
using System.Text.RegularExpressions;

public static class PortableRuntime
{
    [DataContract]
    private sealed class Manifest
    {
        [DataMember(Name = "schemaVersion", IsRequired = true)] public object Schema { get; set; }
        [DataMember(Name = "platform", IsRequired = true)] public string Platform { get; set; }
        [DataMember(Name = "python", IsRequired = true)] public Pin Python { get; set; }
    }

    [DataContract]
    private sealed class Pin
    {
        [DataMember(Name = "version", IsRequired = true)] public string Version { get; set; }
        [DataMember(Name = "request", IsRequired = true)] public string Request { get; set; }
    }

    private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);

    private static void CheckPath(string path)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Runtime paths must not contain links.");
    }

    private static string LocalFile(string root, long limit, params string[] parts)
    {
        string path = root;
        foreach (string part in parts)
        {
            path = Path.Combine(path, part);
            CheckPath(path);
        }
        var file = new FileInfo(path);
        if (!file.Exists || file.Length < 1 || file.Length > limit)
            throw new InvalidDataException("Missing or invalid runtime file.");
        return path;
    }

    // DataContractJsonSerializer stops after the first object. Reject trailing
    // values before passing the bounded document to the real JSON parser.
    private static void CheckEnvelope(string text)
    {
        text = text.Trim();
        if (text.Length < 2 || text[0] != '{')
            throw new InvalidDataException("Expected a runtime manifest object.");
        bool quoted = false;
        int depth = 0;
        for (int i = 0; i < text.Length; i++)
        {
            char c = text[i];
            if (quoted && c == '\\') { i++; continue; }
            if (c == '"') quoted = !quoted;
            else if (!quoted && c == '{') depth++;
            else if (!quoted && c == '}' && --depth == 0)
            {
                if (i == text.Length - 1) return;
                break;
            }
        }
        throw new InvalidDataException("Incomplete manifest or extra data.");
    }

    private static Pin ReadPin(string root)
    {
        string path = LocalFile(root, 1024 * 1024, "toolchain.json");
        byte[] bytes = File.ReadAllBytes(path);
        CheckEnvelope(Utf8.GetString(bytes));
        var reader = new DataContractJsonSerializer(typeof(Manifest));
        Manifest manifest;
        using (var stream = new MemoryStream(bytes, false))
            manifest = (Manifest)reader.ReadObject(stream);
        if (manifest == null || !(manifest.Schema is int) || (int)manifest.Schema != 1 ||
            manifest.Platform != "windows-x86_64" || manifest.Python == null)
            throw new InvalidDataException("Unsupported runtime manifest.");
        Pin pin = manifest.Python;
        if (!Regex.IsMatch(pin.Version ?? "", @"\A3\.13\.(?:0|[1-9][0-9]{0,2})\z") ||
            pin.Request != "cpython-" + pin.Version + "-windows-x86_64-none")
            throw new InvalidDataException("Expected the pinned Windows CPython runtime.");
        return pin;
    }

    private static bool OldHomeMatches(string value, string request)
    {
        // Validate as text, not with GetFullPath: never resolve an obsolete drive or share.
        string path = value.Replace('\\', '/').TrimEnd('/');
        bool absolute = Regex.IsMatch(path, @"\A[A-Za-z]:/") ||
            (Path.DirectorySeparatorChar == '/' && value.StartsWith("/", StringComparison.Ordinal) &&
                !path.StartsWith("//", StringComparison.Ordinal));
        return absolute && path.IndexOf("/../", StringComparison.Ordinal) < 0 &&
            path.EndsWith("/.tools/python/" + request, StringComparison.OrdinalIgnoreCase);
    }

    private static string Retarget(string text, Pin pin, string home)
    {
        var keys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        int start = -1, length = 0;
        bool isolated = false;
        foreach (Match match in Regex.Matches(text, @"[^\r\n]+"))
        {
            string line = match.Value;
            string trimmed = line.TrimStart();
            if (trimmed.Length == 0 || trimmed.StartsWith("#") || trimmed.StartsWith(";")) continue;
            int split = line.IndexOf('=');
            if (split < 1) throw new InvalidDataException("Invalid configuration field.");
            string key = line.Substring(0, split).Trim().ToLowerInvariant();
            string value = line.Substring(split + 1).Trim();
            if (key.Length == 0 || !keys.Add(key) || line.IndexOf('\0') >= 0)
                throw new InvalidDataException("Duplicate or invalid configuration field.");
            if (key.StartsWith("home", StringComparison.Ordinal))
            {
                if (key != "home" || line != trimmed || !OldHomeMatches(value, pin.Request))
                    throw new InvalidDataException("Invalid virtual environment home.");
                start = match.Index;
                length = match.Length;
            }
            if (key == "include-system-site-packages")
                isolated = value.Equals("false", StringComparison.OrdinalIgnoreCase);
            if ((key == "version" || key == "version_info") && value != pin.Version)
                throw new InvalidDataException("Virtual environment version mismatch.");
            if (key == "implementation" && value != "CPython")
                throw new InvalidDataException("Unexpected interpreter.");
        }
        if (start < 0 || !isolated) throw new InvalidDataException("Missing home or isolation.");
        // Never probe the previous home: it can be on another drive or a network share.
        return text.Remove(start, length).Insert(start, "home = " + home);
    }

    public static void Relocate(string root)
    {
        root = Path.GetFullPath(root);
        if (root.StartsWith(@"\\", StringComparison.Ordinal))
            throw new InvalidDataException("Use a local installation directory.");
        for (DirectoryInfo folder = new DirectoryInfo(root); folder != null; folder = folder.Parent)
            CheckPath(folder.FullName);
        Pin pin = ReadPin(root);
        string runtime = LocalFile(root, long.MaxValue, ".tools", "python", pin.Request, "python.exe");
        LocalFile(root, long.MaxValue, ".venv", "Scripts", "python.exe");
        string config = LocalFile(root, 65536, ".venv", "pyvenv.cfg");
        string original = Utf8.GetString(File.ReadAllBytes(config));
        string updated = Retarget(original.TrimStart('\uFEFF'), pin, Path.GetDirectoryName(runtime));
        if (original == updated) return;
        if (Utf8.GetByteCount(updated) > 65536) throw new InvalidDataException("Configuration too large.");
        string temporary = config + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                byte[] bytes = Utf8.GetBytes(updated);
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush(true);
            }
            CheckPath(config);
            if (Utf8.GetString(File.ReadAllBytes(config)) != original)
                throw new IOException("The configuration changed during relocation.");
            File.Replace(temporary, config, null);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }
}
