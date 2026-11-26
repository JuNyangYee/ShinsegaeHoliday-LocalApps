using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

// Windows reserves the reader's keyboard interface. Raw Input identifies its physical
// source even when another window has focus and before the Korean IME translates keys.
public sealed class UsbTagInput : NativeWindow, IDisposable
{
    [StructLayout(LayoutKind.Sequential)]
    struct Device { public ushort page, usage; public uint flags; public IntPtr window; }
    [StructLayout(LayoutKind.Sequential)]
    struct Header { public uint type, size; public IntPtr device, param; }
    [DllImport("user32.dll", SetLastError = true)]
    static extern bool RegisterRawInputDevices(Device[] devices, uint count, uint size);
    [DllImport("user32.dll")]
    static extern uint GetRawInputData(IntPtr input, uint command, IntPtr buffer, ref uint size, uint headerSize);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern uint GetRawInputDeviceInfo(IntPtr device, uint command, StringBuilder name, ref uint size);

    readonly string identity;
    readonly StringBuilder tag = new StringBuilder();
    readonly Stopwatch gap = new Stopwatch();
    readonly Timer timer = new Timer();
    bool invalid;

    public UsbTagInput(string deviceId)
    {
        identity = "#" + deviceId.ToUpperInvariant();
        CreateHandle(new CreateParams { Parent = new IntPtr(-3) });
        var device = new Device { page = 1, usage = 6, flags = 0x100, window = Handle };
        if (!RegisterRawInputDevices(new[] { device }, 1, (uint)Marshal.SizeOf(typeof(Device))))
            throw new System.ComponentModel.Win32Exception();
        timer.Interval = 40;
        timer.Tick += delegate { if (gap.IsRunning && gap.ElapsedMilliseconds >= 160) FinishTag(); };
        timer.Start();
    }

    void FinishTag()
    {
        if (!invalid && tag.Length >= 8) Console.WriteLine(tag.ToString());
        tag.Clear();
        invalid = false;
        gap.Reset();
    }

    void ReadKey(IntPtr input)
    {
        uint headerSize = (uint)Marshal.SizeOf(typeof(Header)), size = headerSize;
        IntPtr buffer = Marshal.AllocHGlobal((int)headerSize + 16);
        try {
            if (GetRawInputData(input, 0x10000005, buffer, ref size, headerSize) != headerSize) return;
            Header header = (Header)Marshal.PtrToStructure(buffer, typeof(Header));
            if (header.type != 1) return;
            uint length = 512;
            var name = new StringBuilder((int)length);
            if (GetRawInputDeviceInfo(header.device, 0x20000007, name, ref length) == uint.MaxValue ||
                name.ToString().IndexOf(identity + "&", StringComparison.OrdinalIgnoreCase) < 0 &&
                name.ToString().IndexOf(identity + "#", StringComparison.OrdinalIgnoreCase) < 0) return;
            size = headerSize + 16;
            if (GetRawInputData(input, 0x10000003, buffer, ref size, headerSize) != headerSize + 16) return;
            int offset = (int)headerSize;
            if ((Marshal.ReadInt16(buffer, offset + 2) & 1) != 0) return; // key up
            int key = Marshal.ReadInt16(buffer, offset + 6);
            if (gap.IsRunning && gap.ElapsedMilliseconds >= 160) FinishTag();
            if (key == 13 || key == 9) { FinishTag(); return; }
            if (key == 16 || key == 160 || key == 161 || key == 20) return; // Shift / Caps Lock
            if (key >= 96 && key <= 105) key = 48 + key - 96;
            if (tag.Length < 64 && ((key >= 48 && key <= 57) || (key >= 65 && key <= 70)))
                tag.Append((char)key);
            else invalid = true;
            gap.Restart();
        } finally { Marshal.FreeHGlobal(buffer); }
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0xFF) ReadKey(m.LParam);
        base.WndProc(ref m);
    }

    public static void Listen(string deviceId, int parentPid)
    {
        using (var reader = new UsbTagInput(deviceId))
        using (var parent = Process.GetProcessById(parentPid))
        using (var timer = new Timer()) {
            timer.Interval = 1000;
            timer.Tick += delegate { if (parent.HasExited) Application.ExitThread(); };
            timer.Start();
            Application.Run();
        }
    }

    public void Dispose() { timer.Dispose(); DestroyHandle(); }
}
