# dsh-sw-forge-feature CHANGELOG

> **版本口径（2026-12-09）**：本包与另四包统一记 `0.1.2`；下文的 `0.4.0` / `0.2.0` 是重置前的过程号，只作历史。

## [0.4.0] - 2026-12-08（真机 SW2024 验收）

### 新增（6 个工具真机通过，1 个受限）
- `sw_feat_pick`：选择层，按法向/最近点选面，按射线选边（SelectByRay，TypeWanted=EDGE）——已验证
- `sw_feat_fillet`：圆角，FeatureFillet3 Options=2（传 0/1 返回空）——已验证，R5 后体积 79082.41736886602 mm³
- `sw_feat_chamfer`：倒角，InsertFeatureChamfer ChamferType=1（传 0 长特征不切料）——已验证，W2 后体积 79650.66666666669 mm³
- `sw_feat_shell`：抽壳，IModelDoc2.InsertFeatureShell(Thickness, Outward)——已验证，2 mm 壳后体积 21616.10543605146 mm³
- `sw_feat_pattern`：线性阵列 FeatureLinearPattern4（20 参）/ 圆周阵列 FeatureCircularPattern4（7 参）——均已验证
- `sw_feat_hole`：front 平面圆孔（草图圆 + extrude cut）——已验证（4 孔 Ø8 贯通）
- `sw_feat_edit`：**受限**，见下方「已知限制」

### 关键实测结论
- 阵列必须「母特征 mark=4 + 方向/轴 mark=1 且 append=True」；append=False 会清掉已选母特征。本机 `SelectionManager.CreateSelectData()` 报 `找不到成员`，避开。
- 圆周阵列自动造基准轴：圆柱面 `InsertAxis2(True)`，无需用户预先建轴；测试件 4 份 360° 等分成功。
- 线性阵列自动选实体 +x 方向直边（顶点 `GetStartVertex`/`GetEndVertex` + `GetPoint`；直接 `edge.GetStartPoint` 枚举不到），无需用户预先画方向辅助草图。
- 贯通孔 `through_all` 时 depth=0 会导致 FeatureCut4 返回空；已加兜底 depth=10 mm，并改按返回对象判成功（成功返回没有 `ok` 键），失败抛 `HOLE_FAILED`。

### 依赖
- 需 `dsh-sw-forge` 核心包（Python 桥通道）
- 圆角 / 倒角 / 抽壳 / 阵列 / 孔 全依赖 `sw_feat_pick` 先选中对象

### 已知限制
- `sw_feat_edit` **无法在本桥可靠修改圆角半径/倒角宽度**：后期绑定 CDispatch 下 `IFilletFeatureData2.DefaultRadius` 读得到（米值），但 `setattr` 读回不变；`AccessSelections` 返回 true 仍不持久，`ModifyDefinition` 用空 `VT_DISPATCH` 第三参返回 true 但体积/读回都不变，返回 false 的情况也不少；索引半径 API（GetRadiusAtIndex / SetRadiusAtIndex）本机不存在；倒角定义对象仅 `Type` 可读，Width/Distance/Angle 全 AttributeError。参考实现改 mate 限位能生效是因为那是另一类特征数据。**不要声称 feat_edit 改成功**。
- `sw_feat_hole` 0.4.0 只在 front 平面（z=0），实体面草图留到 0.4.1
- `sw_feat_pattern` 的 `direction_name` / `axis` 参数在 0.4.0 实际被忽略（方向/轴自动推导），保留仅为参数兼容
