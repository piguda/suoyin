# 二维码扫不出来的坑（BOM）

生成分享卡片时，`当前链接.txt` 里的链接有时会带 UTF-8 BOM（`\ufeff`），
这段不可见字符会被编进二维码内容里，导致手机扫码后打开的是一个坏链接，
浏览器提示“网址无效”。

## 排查顺序

1. 用十六进制看文件头：`Format-Hex .\当前链接.txt`，开头是 `EF BB BF` 就是 BOM。
2. 二维码静区（quiet zone）小于 4 个模块时，也会出现“能扫但识别慢”的假象。
3. 卡片缩放到 0.9 倍时，模块边缘糊掉，同样扫不出——先排除渲染问题再怀疑内容。

## 修复

PowerShell 写文件时用 `Set-Content -Encoding UTF8NoBOM`；
Python 侧统一 `Path(...).read_text(encoding="utf-8-sig")`，
输出图片前再 `lstrip("\ufeff")` 兜底一次。

另外确认 `qrcode.QRCode(border=4, box_size=10)`，border 就是静区模块数，不要小于 4。
