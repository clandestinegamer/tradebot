# Draws windows/icon.ico from the same design as dashboard/icon.svg (dark tile, green chart line, blue dot).
# Only needed if the design changes; icon.ico is committed.  Run on a Windows PC:
#   powershell -ExecutionPolicy Bypass -File windows\make_icon.ps1
Add-Type -AssemblyName System.Drawing
$sizes = 16, 24, 32, 48, 64, 128, 256
$pngs = foreach ($n in $sizes) {
    $bmp = New-Object System.Drawing.Bitmap $n, $n
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $k = $n / 512.0
    $r = 112 * $k * 2
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc(0, 0, $r, $r, 180, 90); $path.AddArc($n - $r - 0.5, 0, $r, $r, 270, 90)
    $path.AddArc($n - $r - 0.5, $n - $r - 0.5, $r, $r, 0, 90); $path.AddArc(0, $n - $r - 0.5, $r, $r, 90, 90)
    $path.CloseFigure()
    $g.FillPath((New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#0d1117'))), $path)
    $pen = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#3fb950')), ([Math]::Max(44 * $k, 1.5))
    $pen.StartCap = 'Round'; $pen.EndCap = 'Round'; $pen.LineJoin = 'Round'
    $pts = [System.Drawing.PointF[]]@(
        (New-Object System.Drawing.PointF (96 * $k), (352 * $k)), (New-Object System.Drawing.PointF (192 * $k), (256 * $k)),
        (New-Object System.Drawing.PointF (256 * $k), (304 * $k)), (New-Object System.Drawing.PointF (400 * $k), (160 * $k)))
    $g.DrawLines($pen, $pts)
    $d = 60 * $k
    $g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#58a6ff'))), (400 * $k - $d / 2), (160 * $k - $d / 2), $d, $d)
    $g.Dispose()
    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    , $ms.ToArray()
}
# ICO file: header, one directory entry per size, then the PNG images.
$out = New-Object System.IO.MemoryStream
$w = New-Object System.IO.BinaryWriter $out
$w.Write([UInt16]0); $w.Write([UInt16]1); $w.Write([UInt16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $n = $sizes[$i]; $b = if ($n -ge 256) { 0 } else { $n }
    $w.Write([byte]$b); $w.Write([byte]$b); $w.Write([byte]0); $w.Write([byte]0)
    $w.Write([UInt16]1); $w.Write([UInt16]32); $w.Write([UInt32]$pngs[$i].Length); $w.Write([UInt32]$offset)
    $offset += $pngs[$i].Length
}
foreach ($p in $pngs) { $w.Write($p) }
[System.IO.File]::WriteAllBytes((Join-Path $PSScriptRoot 'icon.ico'), $out.ToArray())
Write-Output "wrote icon.ico"
