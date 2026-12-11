# 知序方舟 · 写实绿主题船模

「我的方舟」默认外观现在使用原创单桅帆船 GLB。墨绿船身、淡绿水线、暖白亚麻帆、
柚木甲板和低饱和黄铜装饰属于原知序方舟界面的绿系。资源随项目提供，不需要 CDN、
Blender、Node.js 或第三方服务即可运行网页。

## 保持原有交互

入口仍是 `window.ArkYacht.mount(canvas, {onHeading, onView})`。现有 Canvas 保留
指针、键盘、六向切换、视角回调、暂停、页面切换时停止与减少动态效果的逻辑。写实船
复用相机参数、横摇和升沉参数，叠到原 Canvas 的阴影和尾流上；海面、知识点 DOM、
学习数据接口与方舟币购买/装备代码不变。

全部船身喷漆可用于写实默认船型。现有其他船型、船帆、旗帜和船灯的几何变体，尚未改造为写实网格。
只要预览或装备其中一种，系统就沿用原完整渲染器以保持外观区分；
取消预览/恢复相应默认装饰后回到写实船。浏览器不支持 WebGL2 或模型加载失败时亦回退。
写实资源只在显示适用外观时加载，不阻塞登录和其他页面。

## 维护与构建

`app/static/ark-model/jade-ark.glb` 由已审核的原创 Blender 船模导出；`recolor.py`
把绿色配色写入原始网页 GLB 的材质，可独立重跑，不修改网格或 UV。
`renderer.mjs` 是可读源文件；生成的运行时 `renderer.js` 一并纳入版本控制。
打包文件中的少量 GLSL 模板空白使用等价的 JavaScript 转义，以通过 Git 空白检查。
依赖为 Three.js 0.183.2（MIT，见静态目录），构建器为 esbuild 0.25.12。

从本服务目录更新打包文件：

```sh
build_dir="$(mktemp -d)"
npm --prefix "$build_dir" install --ignore-scripts --no-audit --no-fund three@0.183.2 esbuild@0.25.12
NODE_PATH="$build_dir/node_modules" "$build_dir/node_modules/.bin/esbuild" \
  tools/ark-model/renderer.mjs --bundle --format=esm --minify --target=es2020 \
  --legal-comments=inline --outfile=app/static/ark-model/renderer.js
cp "$build_dir/node_modules/three/LICENSE" app/static/ark-model/THREE-LICENSE.txt
```

从原始网页船模重建主题资源：

```sh
python tools/ark-model/recolor.py Zhixu-Ark-Web.glb app/static/ark-model/jade-ark.glb
```

运行 `python -m pytest -q`。启动项目后，在浏览器登录「方舟展示」,
确认知识点标签、播放/暂停、拖动和键盘、六个固定视角、喷漆及旧装饰预览。
禁用 WebGL2 或拦截 GLB 请求后，应仍显示原方舟、可播放航行、可显示知识点。
