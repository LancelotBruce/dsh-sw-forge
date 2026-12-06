# dsh-sw-forge-mesh

SolidWorks 网格与逆向，给 DeepSeek Harness 用。系列里的第三包。

四个工具，回答一个问题：**STL 导进 SW 之后，能不能逆向成可加工的 B-Rep？**

| 工具 | 用途 |
| --- | --- |
| `sw_mesh_import` | 导入 STL，指定模型类型与单位 |
| `sw_mesh_info` | 网格体数量、三角面总数、包围盒 |
| `sw_mesh_to_surface` | 网格拟合曲面（`SurfaceFromMesh`） |
| `sw_mesh_compare` | 网格包围盒 vs 实体包围盒，逆向验收 |

---

## 结论先摆出来

**能，但不能直接来。**

STL 导入后是 **MeshBody**（`swBodyType_e` 里 `swMeshBody = 6`），是 SW 认可的一等 Body 类型，
不是"认不出来的垃圾"。但**它没有 Face / Edge 拓扑**——`GetFaces()` / `GetEdges()` 返回空。

于是：

- 面/边选择、圆角、打孔、抽壳，对它全部无效
- 导出 STEP 也不行（STEP 要 B-Rep）
- 把导入偏好设成 `Solid` 只是打个"实心"的分类标签，**不是**变成 B-Rep

唯一走得通的路线：

```
sw_mesh_import → sw_mesh_info（量基准）
              → sw_mesh_to_surface（拟合曲面）
              → sw_surf_stitch（缝合）
              → sw_surf_thicken（加厚）
              → sw_mesh_compare（验收）
```

后两步在 `dsh-sw-forge-surface` 里。

---

## 依赖

必须先装并启用 `dsh-sw-forge`（核心包）。逆向完整闭环还需要 `dsh-sw-forge-surface`。

```powershell
cd E:\DevTools\dsh\profiles\desktop
npm install D:\DSH-MODELING\dsh-sw-forge\packages\core
npm install D:\DSH-MODELING\dsh-sw-forge\packages\mesh
npm install D:\DSH-MODELING\dsh-sw-forge\packages\surface   # 想走完整闭环才需要
```

---

## 单位是最容易出错的地方

STL 文件里不含单位信息。导入时 `unit` 传错，整个模型会差 1000 倍，而且 SW 不会提醒。

```jsonc
sw_mesh_import({ "path": "D:\\件.stl", "modelType": "solid", "unit": "mm" })
```

---

## 状态

0.1.0 的四个工具**全部未在真机 SolidWorks 上跑过**。

`sw_mesh_to_surface` 的 `auto` 曲面类型（传给 `SurfaceFromMesh` 的是 `-1`）不是官方文档里的值，是硬凑的。实机报错就改成 `plane` / `cylinder` / `bsurf`。

详细取舍见 `CHANGELOG.md`。