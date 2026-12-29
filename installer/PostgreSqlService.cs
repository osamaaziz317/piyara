using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using Microsoft.Win32.SafeHandles;

internal sealed class PostgreSqlService : ServiceBase
{
    private readonly string data = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
        "FM Solutions Demo", "PostgreSQL");
    private readonly object logLock = new object();
    private SafeFileHandle processJob;
    private Process server;
    private volatile bool stopping;

    private PostgreSqlService()
    {
        ServiceName = "FMSolutionsDemoPostgreSQL18";
        AutoLog = false;
        CanShutdown = true;
    }

    private Process NewProcess(string executable, string arguments)
    {
        string bin = AppDomain.CurrentDomain.BaseDirectory;
        var start = new ProcessStartInfo(Path.Combine(bin, executable), arguments + " -D \"" + data + "\"")
        {
            WorkingDirectory = bin,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        };
        start.EnvironmentVariables["COMSPEC"] = Path.Combine(Environment.SystemDirectory, "cmd.exe");
        var process = new Process { StartInfo = start };
        process.OutputDataReceived += (sender, entry) => Log(entry.Data);
        process.ErrorDataReceived += (sender, entry) => Log(entry.Data);
        return process;
    }

    private void Log(string line)
    {
        if (line == null) return;
        lock (logLock)
        {
            try
            {
                string path = Path.Combine(data, "fm-service.log");
                if (File.Exists(path) && new FileInfo(path).Length >= 5 * 1024 * 1024)
                {
                    File.Delete(path + ".1");
                    File.Move(path, path + ".1");
                }
                File.AppendAllText(path, line + Environment.NewLine);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static void StartChild(Process process)
    {
        process.Start();
        process.StandardInput.Close();
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
    }

    protected override void OnStart(string[] args)
    {
        stopping = false;
        try
        {
            processJob = OwnProcessTree();
        }
        catch (Win32Exception error)
        {
            Log("Could not protect the PostgreSQL process tree: " + error.Message);
            throw;
        }
        server = NewProcess("postgres.exe", "");
        StartChild(server);
        server.Exited += (sender, entry) =>
        {
            if (stopping) return;
            int code = ((Process)sender).ExitCode;
            Log("PostgreSQL exited with code " + code);
            ExitCode = code == 0 ? 0 : 1;
            Stop();
        };
        server.EnableRaisingEvents = true;
    }

    protected override void OnStop()
    {
        RequestAdditionalTime(60000);
        StopPostgreSql();
    }

    protected override void OnShutdown()
    {
        StopPostgreSql();
    }

    private void StopPostgreSql()
    {
        stopping = true;
        if (server == null) return;
        if (!server.HasExited)
        {
            using (var stop = NewProcess("pg_ctl.exe", "stop -m fast -w -t 40"))
            {
                StartChild(stop);
                if (!stop.WaitForExit(45000) || stop.ExitCode != 0 || !server.WaitForExit(10000))
                    throw new InvalidOperationException("PostgreSQL did not shut down cleanly.");
            }
        }
        server.WaitForExit();
        server.Dispose();
        server = null;
    }

    private static void Main()
    {
        var service = new PostgreSqlService();
        Run(service);
        // Hold the non-inheritable job handle until the service process exits.
        GC.KeepAlive(service.processJob);
    }

    private static SafeFileHandle OwnProcessTree()
    {
        const int extendedLimitInformation = 9;
        const uint killOnJobClose = 0x2000;
        SafeFileHandle job = CreateJobObject(IntPtr.Zero, null);
        var limits = new ExtendedJobLimits();
        limits.Basic.LimitFlags = killOnJobClose;
        if (job.IsInvalid ||
            !SetInformationJobObject(job, extendedLimitInformation, ref limits, Marshal.SizeOf(typeof(ExtendedJobLimits))) ||
            !AssignProcessToJobObject(job, Process.GetCurrentProcess().Handle))
        {
            int error = Marshal.GetLastWin32Error();
            job.Dispose();
            throw new Win32Exception(error);
        }
        return job;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicJobLimits
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobIoCounters
    {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
        public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedJobLimits
    {
        public BasicJobLimits Basic;
        public JobIoCounters IoCounters;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true, EntryPoint = "CreateJobObjectW")]
    private static extern SafeFileHandle CreateJobObject(IntPtr securityAttributes, string name);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(SafeFileHandle job, int infoClass, ref ExtendedJobLimits limits, int size);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, IntPtr process);
}
