// A bounded Win32 drag target for background comparisons, intentionally without mouse capture.
// No activating, shortcuts, clipboard, file dialogs, or inspection of other windows.
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

class BemteviDragTarget : Form {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    readonly Timer expiry = new Timer();
    readonly Bitmap board = new Bitmap(440, 230);
    readonly Pen ink = new Pen(Color.FromArgb(57, 197, 187), 4);
    Point? last;
    int moves, down, up;
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams {
        get { var c=base.CreateParams; c.ExStyle |= 0x08000000; return c; }
    }
    public BemteviDragTarget(int x, int y) {
        Text = "Bemtevi - teste local";
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        Bounds = new Rectangle(x,y,board.Width,board.Height);
        DoubleBuffered = true;
        AutoScaleMode = AutoScaleMode.None;
        ink.StartCap = ink.EndCap = LineCap.Round;
        expiry.Interval = 90000;
        expiry.Tick += (a,b) => Close();
        expiry.Start();
        ResetBoard();
    }
    void ResetBoard() {
        last = null;
        moves = down = up = 0;
        using (Graphics g = Graphics.FromImage(board)) {
            g.Clear(Color.White);
            g.FillRectangle(Brushes.MidnightBlue,0,0,440,35);
            g.DrawString("Bemtevi     /     Teste de arrasto em segundo plano",SystemFonts.DialogFont,Brushes.White,13,9);
            g.DrawRectangle(Pens.SteelBlue,0,0,439,229);
        }
        Invalidate();
    }
    protected override void OnPaint(PaintEventArgs e) {
        e.Graphics.DrawImageUnscaled(board,0,0);
    }
    protected override void WndProc(ref Message m) {
        Point p;
        switch (m.Msg) {
            case 0x21: m.Result = new IntPtr(3); return; // MA_NOACTIVATE
            case 0x8010: ResetBoard();return;
            case 0x8011: m.Result = new IntPtr(moves);return;
            case 0x8012: m.Result = new IntPtr(down);return;
            case 0x8013: m.Result = new IntPtr(up);return;
            case 0x201:
                down = (int)m.LParam;
                last = new Point((short)m.LParam.ToInt64(), (short)(m.LParam.ToInt64()>>16));
                return;
            case 0x202:
                up = (int)m.LParam;
                last = null;
                return;
            case 0x200:
                p = new Point((short)m.LParam.ToInt64(), (short)(m.LParam.ToInt64()>>16));
                if (last.HasValue && (m.WParam.ToInt64()&1)==1 && ClientRectangle.Contains(p)) {
                    using (Graphics g = Graphics.FromImage(board)) g.DrawLine(ink,last.Value,p);
                    last = p;
                    moves++;
                    Invalidate();
                }
                return;
        }
        base.WndProc(ref m);
    }
    [STAThread]
    static void Main(string[] args) {
        SetProcessDPIAware();
        Application.Run(new BemteviDragTarget(Int32.Parse(args[0]),Int32.Parse(args[1])));
    }
}
