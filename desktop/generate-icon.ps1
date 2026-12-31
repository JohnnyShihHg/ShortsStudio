param(
    [string]$OutIco = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($OutIco)) {
    $OutIco = Join-Path $PSScriptRoot "ShortsStudio.ico"
}

Add-Type -AssemblyName System.Drawing

$sizes = @(16, 32, 48)
$pngList = New-Object System.Collections.Generic.List[byte[]]

foreach ($sz in $sizes) {
    $bmp = New-Object System.Drawing.Bitmap($sz, $sz)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias

    # Ink dark frame
    $bgBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 22, 19, 15))
    $g.FillRectangle($bgBrush, 0, 0, $sz, $sz)

    # Warm paper inner 9:16 poster card
    $paperBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 244, 238, 227))
    $padY = [int][Math]::Max(2, [Math]::Round($sz * 0.12))
    $cardH = $sz - ($padY * 2)
    $cardW = [int][Math]::Max(4, [Math]::Round($cardH * 9.0 / 16.0))
    $padX = [int][Math]::Round(($sz - $cardW) / 2.0)
    $g.FillRectangle($paperBrush, $padX, $padY, $cardW, $cardH)

    # Vermilion accent bar at top of poster
    $accentBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 200, 40, 30))
    $barH = [int][Math]::Max(2, [Math]::Round($cardH * 0.22))
    $g.FillRectangle($accentBrush, $padX, $padY, $cardW, $barH)

    $g.Dispose()
    $bgBrush.Dispose()
    $paperBrush.Dispose()
    $accentBrush.Dispose()

    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $pngList.Add($ms.ToArray())
    $ms.Dispose()
    $bmp.Dispose()
}

$fs = [System.IO.File]::Open($OutIco, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write)
$bw = New-Object System.IO.BinaryWriter($fs)

# ICONDIR header
$bw.Write([uint16]0)
$bw.Write([uint16]1)
$bw.Write([uint16]$sizes.Count)

$offset = 6 + (16 * $sizes.Count)
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $sz = $sizes[$i]
    $data = $pngList[$i]
    $bw.Write([byte]$sz)
    $bw.Write([byte]$sz)
    $bw.Write([byte]0)
    $bw.Write([byte]0)
    $bw.Write([uint16]1)
    $bw.Write([uint16]32)
    $bw.Write([uint32]$data.Length)
    $bw.Write([uint32]$offset)
    $offset += $data.Length
}

foreach ($data in $pngList) {
    $bw.Write($data)
}

$bw.Dispose()
$fs.Dispose()
Write-Host "[desktop] Generated icon $OutIco"
