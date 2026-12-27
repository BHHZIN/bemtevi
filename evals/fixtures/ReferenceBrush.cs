// Reference-copy control for the drawing benchmark. No window or input APIs.
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Globalization;
using System.Text;

class ReferenceBrush {
    const int MaxDimension = 4096;
    const int MaxSamples = 4200000;
    static void Limits(int w,int h) {
        if (w<=0 || h<=0 || w>MaxDimension || h>MaxDimension || w*h>MaxSamples)
            throw new InvalidDataException("Unsupported canvas size");
    }

    // Endpoints are exclusive. Transparent background is left untouched.
    static void Encode(string source,string strokes) {
        using (var image=new Bitmap(source))
        using (var writer=new StreamWriter(new FileStream(strokes,FileMode.CreateNew),new UTF8Encoding(false))) {
            int w=image.Width, h=image.Height;
            Limits(w,h);
            writer.WriteLine("BTV1 {0} {1}",w,h);
            for(int y=0;y<h;y++) {
                int x=0;
                while(x<w) {
                    Color c=image.GetPixel(x,y);
                    int end=x+1;
                    while(end<w && image.GetPixel(end,y).ToArgb()==c.ToArgb())end++;
                    if(c.A!=0)writer.WriteLine("{0} {1} {2} {3:X8}",y,x,end,c.ToArgb());
                    x=end;
                }
            }
        }
    }

    static void Replay(string strokes,string target) {
        using (var reader=new StreamReader(strokes)) {
            var header=reader.ReadLine().Split(' ');
            if(header.Length!=3 || header[0]!="BTV1")throw new InvalidDataException("Bad header");
            int w=int.Parse(header[1]),h=int.Parse(header[2]);
            Limits(w,h);
            using(var canvas=new Bitmap(w,h,PixelFormat.Format32bppArgb)) {
                int lastY=-1, lastX=0, count=0, area=0;
                string line;
                while((line=reader.ReadLine())!=null) {
                    var a=line.Split(' ');
                    if(a.Length!=4 || a[3].Length!=8)throw new InvalidDataException("Malformed stroke");
                    int y=int.Parse(a[0]), x=int.Parse(a[1]), end=int.Parse(a[2]);
                    var ink=Color.FromArgb(int.Parse(a[3],NumberStyles.HexNumber,CultureInfo.InvariantCulture));
                    if(y<0 || y>=h || x<0 || end>w || end<=x || y<lastY || (y==lastY && x<lastX) || ink.A==0)
                        throw new InvalidDataException("Out of bounds or overlapping stroke");
                    for(int i=x;i<end;i++)canvas.SetPixel(i,y,ink);
                    area+=end-x;
                    count++;
                    lastY=y;
                    lastX=end;
                }
                using(var output=new FileStream(target,FileMode.CreateNew))canvas.Save(output,ImageFormat.Png);
                Console.WriteLine("strokes={0} samples={1}",count,area);
            }
        }
    }

    public static int Main(string[] args) {
        try {
            if(args.Length!=3 || (args[0]!="encode" && args[0]!="replay"))return 2;
            if(args[0]=="encode")Encode(args[1],args[2]);
            else Replay(args[1],args[2]);
            return 0;
        } catch(Exception e) {
            Console.Error.WriteLine(e.GetType().Name);
            return 1;
        }
    }
}