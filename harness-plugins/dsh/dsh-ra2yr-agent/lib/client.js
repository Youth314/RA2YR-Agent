window.__ModuleLoader__.load({
	id: "dsh-ra2yr-agent",
	factory: (require) => {
		var module = { exports: {} };
		var exports = module.exports;
		Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
		let _deepseek_ai_dsh_client_ui_primitives = require("@deepseek-ai/dsh-client-ui-primitives");
		let react = require("react");
		let react_jsx_runtime = require("react/jsx-runtime");
		//#region src/client/map-selector.tsx
		/** Browsing is read-only; selecting a map only changes the parent's draft. */
		function MapSelector({ rpc, directory, mapPath, onDirectoryChange, onSelect }) {
			const [catalog, setCatalog] = (0, react.useState)(null);
			const [refresh, setRefresh] = (0, react.useState)(0);
			const [loading, setLoading] = (0, react.useState)(false);
			const [error, setError] = (0, react.useState)(null);
			const [search, setSearch] = (0, react.useState)("");
			const [preview, setPreview] = (0, react.useState)(null);
			const maps = catalog?.directory === directory ? catalog.maps : [];
			const selected = maps.find((map) => map.path === mapPath);
			(0, react.useEffect)(() => {
				let active = true;
				setCatalog(null);
				setError(null);
				setLoading(directory !== "");
				if (directory === "") return void 0;
				const timer = setTimeout(() => {
					rpc.call("/api", "ra2yr-config/maps", { directory }).then((result) => {
						if (!active) return;
						if (!result.ok) throw new Error(result.error.message);
						const value = result.value;
						setCatalog({
							directory,
							...value
						});
					}).catch((cause) => {
						if (active) setError(cause instanceof Error ? cause.message : String(cause));
					}).finally(() => {
						if (active) setLoading(false);
					});
				}, 350);
				return () => {
					active = false;
					clearTimeout(timer);
				};
			}, [
				rpc,
				directory,
				refresh
			]);
			(0, react.useEffect)(() => {
				let active = true;
				setPreview(null);
				if (selected === void 0 || !selected.hasPreview) return void 0;
				rpc.call("/api", "ra2yr-config/map-preview", {
					directory,
					path: selected.path
				}).then((result) => {
					if (!active) return;
					if (!result.ok) throw new Error(result.error.message);
					setPreview({
						path: mapPath,
						url: result.value,
						error: null
					});
				}).catch((cause) => {
					if (active) setPreview({
						path: mapPath,
						url: null,
						error: cause instanceof Error ? cause.message : String(cause)
					});
				});
				return () => {
					active = false;
				};
			}, [
				rpc,
				directory,
				mapPath,
				selected,
				refresh
			]);
			const query = search.trim().toLocaleLowerCase();
			const filtered = maps.filter((map) => `${map.name} ${map.fileName}`.toLocaleLowerCase().includes(query));
			const image = preview?.path === mapPath ? preview : null;
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
				/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
					style: {
						display: "flex",
						alignItems: "end",
						flexWrap: "wrap",
						gap: 8
					},
					children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
						style: {
							display: "flex",
							flexDirection: "column",
							gap: 4,
							flex: "1 1 240px"
						},
						children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
							style: {
								fontSize: 12,
								opacity: .65
							},
							children: "地图目录（绝对路径）"
						}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Input, {
							value: directory,
							placeholder: "留空则使用手工地图路径",
							onChange: (event) => {
								onDirectoryChange(event.target.value);
							}
						})]
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
						variant: "outline",
						size: "sm",
						disabled: directory === "" || loading,
						onClick: () => {
							setRefresh((value) => value + 1);
						},
						children: "刷新列表"
					})]
				}),
				/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
					style: {
						margin: 0,
						fontSize: 12,
						opacity: .65
					},
					children: "只扫描目录当前层的 .map；预览使用同名 .png，不读取地图包或内嵌预览。"
				}),
				error !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
					role: "alert",
					style: {
						margin: 0,
						color: "#e5484d"
					},
					children: error
				}),
				catalog?.directory === directory && catalog.warnings.length > 0 && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("details", { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("summary", { children: [
					"扫描提示（",
					catalog.warnings.length,
					"）"
				] }), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("ul", { children: catalog.warnings.map((warning, index) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("li", { children: warning }, index)) })] }),
				directory !== "" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
					style: {
						display: "flex",
						flexWrap: "wrap",
						gap: 16
					},
					children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						style: {
							flex: "1 1 250px",
							minWidth: 0
						},
						children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Input, {
							"aria-label": "搜索地图",
							value: search,
							placeholder: "搜索名称或文件名",
							onChange: (event) => {
								setSearch(event.target.value);
							}
						}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
							role: "group",
							"aria-label": "地图列表",
							style: {
								maxHeight: 280,
								overflowY: "auto",
								marginTop: 8
							},
							children: loading ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", { children: "正在扫描地图…" }) : filtered.length === 0 ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
								style: { opacity: .65 },
								children: maps.length === 0 ? "没有可选地图。可在下方手工填写路径。" : "没有匹配的地图。"
							}) : filtered.map((map) => /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(_deepseek_ai_dsh_client_ui_primitives.Button, {
								variant: map.path === mapPath ? "primary" : "ghost",
								size: "sm",
								"aria-pressed": map.path === mapPath,
								onClick: () => {
									onSelect(map.path);
								},
								style: {
									display: "flex",
									width: "100%",
									justifyContent: "space-between",
									height: "auto",
									padding: 8
								},
								children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("span", {
									style: {
										minWidth: 0,
										textAlign: "left",
										overflowWrap: "anywhere"
									},
									children: [
										map.name,
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("br", {}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("small", {
											style: { opacity: .65 },
											children: map.fileName
										})
									]
								}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("small", {
									style: { flexShrink: 0 },
									children: map.startingPoints > 0 ? `${map.startingPoints} 人` : "人数未知"
								})]
							}, map.path))
						})]
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						style: {
							flex: "1 1 250px",
							minWidth: 0,
							border: "1px solid rgba(128,128,128,0.2)",
							borderRadius: 8,
							padding: 12
						},
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("strong", { children: selected?.name ?? "地图预览" }),
							image?.url != null ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("img", {
								src: image.url,
								alt: `${selected?.name ?? "地图"}预览`,
								onError: () => {
									setPreview({
										path: mapPath,
										url: null,
										error: "PNG 无法显示"
									});
								},
								style: {
									display: "block",
									width: "100%",
									maxHeight: 280,
									objectFit: "contain",
									marginTop: 8
								}
							}) : /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
								style: { opacity: .65 },
								children: image?.error ?? (selected === void 0 ? "选择列表中的地图查看预览；手工路径不提供预览。" : selected.hasPreview && image === null ? "正在读取预览…" : "没有同名 PNG 预览。")
							}),
							selected !== void 0 && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
								style: {
									fontSize: 12,
									opacity: .65
								},
								children: selected.startingPoints > 0 ? `支持 ${selected.startingPoints} 名玩家` : "未识别到出生点"
							})
						]
					})]
				}),
				/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
					style: {
						display: "flex",
						flexDirection: "column",
						gap: 4
					},
					children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
						style: {
							fontSize: 12,
							opacity: .65
						},
						children: "所选地图文件（也可手工填写绝对路径）"
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Input, {
						value: mapPath,
						onChange: (event) => {
							onSelect(event.target.value);
						}
					})]
				})
			] });
		}
		//#endregion
		//#region src/prepare-progress.ts
		/** Browser-safe preparation phases and the stdout progress protocol. */
		const PREPARE_STEP_INFO = {
			inputs: {
				title: "校验准备输入",
				description: "检查配置、归档、源码和引擎产物。"
			},
			verify: {
				title: "校验现有游戏目录",
				description: "核对文件摘要和硬链接，保护已有文件。"
			},
			display: {
				title: "生成显示配置",
				description: "计算分辨率、窗口及显示后端配置。"
			},
			process_check: {
				title: "检查游戏进程",
				description: "确认目标游戏已关闭，无法确认时停止准备。"
			},
			deploy: {
				title: "部署游戏文件",
				description: "比较文件，只替换需要更新的内容。"
			},
			record: {
				title: "写入准备清单",
				description: "记录文件摘要与来源，供下次校验使用。"
			}
		};
		const PREPARE_DETAIL_LABELS = {
			vendor: "正在核验源码与来源信息",
			scan_resources: "正在发现游戏资源文件"
		};
		//#endregion
		//#region src/client/prepare-progress.tsx
		const BLUE = "#3b82f6";
		const GREEN = "#30a46c";
		const RED = "#e5484d";
		const MUTED_BORDER = "rgba(128,128,128,0.25)";
		const ANIMATIONS = `
@keyframes ra2yr-prepare-progress-spin-v1 { to { transform: rotate(360deg); } }
@keyframes ra2yr-prepare-progress-pulse-v1 { 50% { opacity: .45; } }
.ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-spinner-v1 {
  animation: ra2yr-prepare-progress-spin-v1 .85s linear infinite;
}
.ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-pulse-v1 {
  animation: ra2yr-prepare-progress-pulse-v1 1.8s ease-in-out infinite;
}
@media (prefers-reduced-motion: reduce) {
  .ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-spinner-v1,
  .ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-pulse-v1 { animation: none; }
}
`;
		const badgeStyle = {
			width: 22,
			height: 22,
			flex: "0 0 22px",
			borderRadius: "50%",
			display: "inline-flex",
			alignItems: "center",
			justifyContent: "center",
			border: `1px solid ${MUTED_BORDER}`,
			fontSize: 12,
			fontVariantNumeric: "tabular-nums"
		};
		function Spinner() {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
				"aria-hidden": "true",
				className: "ra2yr-prepare-progress-spinner-v1",
				style: {
					display: "inline-block",
					width: 12,
					height: 12,
					boxSizing: "border-box",
					border: "2px solid rgba(59,130,246,0.25)",
					borderTopColor: BLUE,
					borderRadius: "50%"
				}
			});
		}
		/** Show only reported completed-phase timings, not a live timer or an estimate. */
		function durationLabel(durationMs) {
			if (durationMs < 1e3) return `${durationMs} 毫秒`;
			if (durationMs < 6e4) return `${(durationMs / 1e3).toFixed(1)} 秒`;
			return `${Math.floor(durationMs / 6e4)} 分 ${Math.floor(durationMs % 6e4 / 1e3)} 秒`;
		}
		function PrepareProgressView({ progress, state }) {
			const running = state === "running";
			const terminal = !running && state !== "idle";
			const failed = state === "failed" || state === "timeout";
			const steps = progress?.steps ?? [];
			const completed = steps.filter((step) => step.state === "succeeded").length;
			const active = steps.find((step) => step.state === "running");
			const failedStep = steps.find((step) => step.state === "failed");
			const current = failedStep ?? active;
			const detail = running && active?.id === "inputs" && progress?.detail != null ? PREPARE_DETAIL_LABELS[progress.detail] : null;
			const outcome = running ? "正在准备" : state === "succeeded" ? "准备完成" : state === "timeout" ? "准备超时" : failed ? "准备失败" : state === "idle" ? "尚未开始准备" : "准备已结束";
			const title = running && current !== void 0 ? PREPARE_STEP_INFO[current.id].title : outcome;
			const description = current !== void 0 && (running || failed) ? PREPARE_STEP_INFO[current.id].description : running ? "等待脚本报告当前步骤，可在日志中查看执行输出。" : terminal ? "以下仅显示已报告的执行结果，不推断未报告步骤已完成。" : "开始准备后将在这里显示实际执行步骤。";
			const liveText = running ? `${outcome}：${title === outcome ? "等待步骤进度" : title}${detail === null ? "" : `，${detail}`}` : `${outcome}${failedStep === void 0 ? "" : `：${PREPARE_STEP_INFO[failedStep.id].title}`}`;
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("section", {
				className: "ra2yr-prepare-progress-v1",
				"aria-label": "准备步骤",
				style: {
					border: `1px solid ${MUTED_BORDER}`,
					borderRadius: 10,
					padding: "12px 14px",
					display: "flex",
					flexDirection: "column",
					gap: 10,
					minWidth: 0,
					fontSize: 13
				},
				children: [
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("style", { children: ANIMATIONS }),
					/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						role: "status",
						"aria-live": "polite",
						"aria-atomic": "true",
						style: {
							display: "flex",
							gap: 8,
							alignItems: "center",
							color: failed ? RED : void 0
						},
						children: [running ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Spinner, {}) : /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
							"aria-hidden": "true",
							style: { color: state === "succeeded" ? GREEN : failed ? RED : void 0 },
							children: state === "succeeded" ? "✓" : failed ? "×" : "·"
						}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
							style: {
								minWidth: 0,
								overflowWrap: "anywhere",
								fontWeight: 600
							},
							children: liveText
						})]
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							opacity: .65,
							fontSize: 12,
							lineHeight: 1.5
						},
						children: description
					}),
					steps.length === 0 ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							opacity: .65,
							fontSize: 12
						},
						children: running ? "当前脚本尚未提供步骤进度，任务仍在运行。" : terminal ? "当前任务未提供步骤进度，请查看任务结果与日志。" : "暂无步骤进度。"
					}) : /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						style: {
							fontSize: 12,
							opacity: .7,
							fontVariantNumeric: "tabular-nums"
						},
						children: [
							"已完成 ",
							completed,
							" / ",
							steps.length,
							" 步"
						]
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("ol", {
						"aria-label": "实际准备步骤",
						style: {
							margin: 0,
							padding: 0,
							listStyle: "none",
							display: "flex",
							flexDirection: "column",
							gap: 8
						},
						children: steps.map((step, index) => {
							const inFlight = running && step.state === "running";
							const succeeded = step.state === "succeeded";
							const stepFailed = step.state === "failed";
							const stopped = terminal && step.state === "running";
							const label = succeeded ? "已完成" : stepFailed ? "失败" : inFlight ? "进行中" : stopped ? "已结束，结果未报告" : terminal ? "未执行 / 未报告" : "等待执行";
							const color = stepFailed ? RED : succeeded ? GREEN : inFlight ? BLUE : void 0;
							const duration = (succeeded || stepFailed) && step.durationMs !== null && Number.isFinite(step.durationMs) && step.durationMs >= 0 ? durationLabel(step.durationMs) : null;
							return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("li", {
								"aria-current": inFlight ? "step" : void 0,
								style: {
									display: "flex",
									alignItems: "flex-start",
									gap: 9,
									minWidth: 0
								},
								children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
									"aria-hidden": "true",
									style: {
										...badgeStyle,
										color
									},
									children: inFlight ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Spinner, {}) : succeeded ? "✓" : stepFailed ? "×" : index + 1
								}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
									style: {
										flex: 1,
										minWidth: 0,
										paddingTop: 2
									},
									children: [
										/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
											style: {
												display: "flex",
												gap: "3px 10px",
												alignItems: "baseline",
												flexWrap: "wrap"
											},
											children: [
												/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
													style: {
														fontWeight: inFlight ? 600 : 400,
														overflowWrap: "anywhere"
													},
													children: PREPARE_STEP_INFO[step.id].title
												}),
												/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
													style: {
														color,
														fontSize: 12,
														opacity: color === void 0 ? .6 : 1
													},
													children: label
												}),
												duration !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("span", {
													style: {
														fontSize: 12,
														opacity: .6
													},
													children: ["耗时 ", duration]
												})
											]
										}),
										inFlight && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
											style: {
												margin: "3px 0 0",
												fontSize: 12,
												opacity: .65,
												lineHeight: 1.5
											},
											children: PREPARE_STEP_INFO[step.id].description
										}),
										inFlight && step.id === "inputs" && detail !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
											style: {
												marginTop: 5,
												paddingLeft: 9,
												borderLeft: `2px solid ${MUTED_BORDER}`,
												fontSize: 12,
												lineHeight: 1.5,
												display: "flex",
												gap: 6,
												alignItems: "baseline"
											},
											children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
												"aria-hidden": "true",
												className: "ra2yr-prepare-progress-pulse-v1",
												style: { color: BLUE },
												children: "●"
											}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", { children: detail })]
										})
									]
								})]
							}, step.id);
						})
					})] })
				]
			});
		}
		//#endregion
		//#region src/slot-map.ts
		/** Unknown maps leave the draft usable; known maps must fit every active row. */
		function slotsMatchMap(slots, waypoints) {
			if (waypoints.length === 0) return true;
			return slots.every((slot, index) => slot.type === "empty" || index < waypoints.length && waypoints.includes(slot.start));
		}
		/** Explicit user action: clear overflow seats and assign the remaining map starts. */
		function fitSlotsToMap(slots, waypoints) {
			if (waypoints.length === 0) return slots.map((slot) => ({ ...slot }));
			return slots.map((slot, index) => index < waypoints.length ? {
				...slot,
				start: waypoints[index]
			} : {
				...slot,
				type: "empty"
			});
		}
		//#endregion
		//#region src/spawn-fields.generated.ts
		/** Every editable spawn.ini setting, in render order. */
		const SPAWN_FIELDS = [
			{
				name: "name",
				key: "Name",
				kind: "text",
				default: "Agent",
				label: "玩家名",
				widget: "field",
				maxLength: 39,
				advanced: false,
				legacy: false
			},
			{
				name: "credits",
				key: "Credits",
				kind: "int",
				default: 1e4,
				label: "初始资金",
				widget: "slider",
				low: 5e3,
				high: 3e4,
				step: 1e3,
				advanced: false,
				legacy: false
			},
			{
				name: "unit_count",
				key: "UnitCount",
				kind: "int",
				default: 10,
				label: "初始单位数",
				widget: "slider",
				low: 1,
				high: 10,
				advanced: false,
				legacy: false
			},
			{
				name: "game_speed",
				key: "GameSpeed",
				kind: "int",
				default: 1,
				label: "游戏速度（越大越慢）",
				widget: "slider",
				low: 0,
				high: 6,
				advanced: false,
				legacy: false
			},
			{
				name: "tech_level",
				key: "TechLevel",
				kind: "int",
				default: 10,
				label: "科技等级",
				widget: "field",
				low: 0,
				high: 10,
				advanced: true,
				legacy: false
			},
			{
				name: "seed",
				key: "Seed",
				kind: "int",
				default: 1,
				label: "随机种子",
				widget: "field",
				low: 0,
				high: 2147483647,
				advanced: true,
				legacy: false
			},
			{
				name: "short_game",
				key: "ShortGame",
				kind: "bool",
				default: true,
				label: "快速游戏",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "bases",
				key: "Bases",
				kind: "bool",
				default: true,
				label: "初始基地",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "mcv_redeploy",
				key: "MCVRedeploy",
				kind: "bool",
				default: true,
				label: "基地车可重部署",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "build_off_ally",
				key: "BuildOffAlly",
				kind: "bool",
				default: true,
				label: "盟友基地旁建造",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "crates",
				key: "Crates",
				kind: "bool",
				default: false,
				label: "箱子",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "multi_engineer",
				key: "MultiEngineer",
				kind: "bool",
				default: true,
				label: "特殊工程师",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "superweapons",
				key: "Superweapons",
				kind: "bool",
				default: true,
				label: "超级武器",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "harvester_truce",
				key: "HarvesterTruce",
				kind: "bool",
				default: false,
				label: "矿车停战",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "bridge_destroy",
				key: "BridgeDestroy",
				kind: "bool",
				default: true,
				label: "桥梁可摧毁",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "allies_allowed",
				key: "AlliesAllowed",
				kind: "bool",
				default: false,
				label: "允许结盟",
				widget: "toggle",
				advanced: false,
				legacy: false
			},
			{
				name: "color",
				key: "Color",
				kind: "int",
				default: 1,
				label: "颜色",
				widget: "field",
				low: 0,
				high: 8,
				advanced: false,
				legacy: true
			},
			{
				name: "ai_players",
				key: "AIPlayers",
				kind: "int",
				default: 1,
				label: "电脑玩家数量",
				widget: "field",
				low: 0,
				high: 7,
				advanced: false,
				legacy: true
			},
			{
				name: "ai_difficulty",
				key: "AIDifficulty",
				kind: "int",
				default: 1,
				label: "电脑难度",
				widget: "field",
				low: 0,
				high: 2,
				advanced: false,
				legacy: true
			}
		];
		/** Type picker entries, difficulty folded into the choice. */
		const SLOT_KINDS = [
			{
				id: "agent",
				label: "Agent",
				type: "agent",
				difficulty: 1
			},
			{
				id: "easy",
				label: "简单电脑",
				type: "computer",
				difficulty: 2
			},
			{
				id: "normal",
				label: "普通电脑",
				type: "computer",
				difficulty: 1
			},
			{
				id: "hard",
				label: "困难电脑",
				type: "computer",
				difficulty: 0
			},
			{
				id: "empty",
				label: "空",
				type: "empty",
				difficulty: 1
			}
		];
		/** countries the lobby offers, in index order. */
		const COUNTRIES = [
			"美国",
			"韩国",
			"法国",
			"德国",
			"英国",
			"利比亚",
			"伊拉克",
			"古巴",
			"俄罗斯",
			"尤里"
		];
		/** colors the lobby offers, in index order. */
		const COLORS = [
			"黄",
			"红",
			"蓝",
			"绿",
			"橙",
			"青",
			"紫",
			"粉"
		];
		/** teams the lobby offers, in index order. */
		const TEAMS = [
			"无",
			"A",
			"B",
			"C",
			"D"
		];
		//#endregion
		//#region src/client/index.tsx
		/**
		* Settings page for the game runtime configuration.
		*
		* The page reads a snapshot through DSH's authenticated `/api` bridge, edits a
		* local copy of the document, and posts it back with the revision it started
		* from, so a file changed by someone else is refused instead of overwritten.
		* Preparation is a separate step: saving a file must not start a multi-gigabyte
		* directory rewrite.
		*
		* Controls follow the DSH primitives so the page matches the surrounding
		* settings surface. Values the file leaves out are shown as the effective
		* default via the placeholder, and toggles show the effective state, writing an
		* explicit value only once touched.
		*
		* @module dsh-ra2yr-agent/client
		*/
		/** Endpoints the host registers. */
		const STATUS_METHOD = "ra2yr-config/status";
		const SAVE_METHOD = "ra2yr-config/save";
		const PREPARE_METHOD = "ra2yr-config/prepare";
		const STATE_METHOD = "ra2yr-mode/state";
		const GRANT_METHOD = "ra2yr-mode/grant";
		const PREPARE_STATUS_METHOD = "ra2yr-config/prepare-status";
		const MAP_METHOD = "ra2yr-config/map";
		/** Section identity shown in the settings navigation. */
		const SECTION_ID = "ra2yr-config";
		/** Form tabs; the JSON view bypasses them and shows the whole document. */
		const FORM_TABS = [
			["match", "对局"],
			["map", "地图"],
			["display", "显示"]
		];
		/** Path fields; editable, but only a re-prepared directory picks them up. */
		const PATH_FIELDS = [
			["source_dir", "游戏源目录"],
			["target_dir", "准备目标目录"],
			["spawner_archive", "出生程序归档"],
			["artifacts_dir", "引擎产物目录"],
			["windows_python", "Windows Python"]
		];
		/** Schema defaults, shown while a field is unset. */
		const SPAWN_DEFAULTS = Object.fromEntries(SPAWN_FIELDS.map((field) => [field.name, field.default]));
		/** Integer fields rendered as a slider plus an exact box. */
		const SPAWN_SLIDERS = SPAWN_FIELDS.filter((field) => field.widget === "slider").map((field) => {
			const base = [
				field.name,
				field.label,
				Number(field.default),
				field.low ?? 0,
				field.high ?? 0
			];
			return field.step === void 0 ? base : [
				base[0],
				base[1],
				base[2],
				base[3],
				base[4],
				field.step
			];
		});
		/** Integer fields the basic view folds away. */
		const SPAWN_ADVANCED_INTS = SPAWN_FIELDS.filter((field) => field.advanced && field.kind === "int").map((field) => [
			field.name,
			field.label,
			field.low ?? 0,
			field.high ?? 0
		]);
		/** Switches, with their effective defaults. */
		const SPAWN_BOOLS = SPAWN_FIELDS.filter((field) => field.kind === "bool").map((field) => [
			field.name,
			field.label,
			field.default === true
		]);
		/** Rows the slot table always shows; the map decides how many are usable. */
		const SLOT_ROWS = 8;
		const COUNTRY_NAMES = COUNTRIES;
		const COLOR_NAMES = COLORS;
		const TEAM_NAMES = TEAMS;
		/** Base service port; seat `i` defaults to `PORT_BASE + i`. */
		const PORT_BASE = 14521;
		/** Text input matching the pickers, used inside table cells. */
		const cellInput = {
			width: "100%",
			boxSizing: "border-box",
			padding: "4px 6px",
			fontSize: 13,
			borderRadius: 6,
			border: "1px solid rgba(128,128,128,0.35)",
			background: "transparent",
			color: "inherit"
		};
		/** A fresh row for one table position. */
		function emptySlot(index) {
			return {
				type: index === 0 ? "agent" : "empty",
				country: 1,
				color: index,
				team: 0,
				start: index,
				difficulty: 1
			};
		}
		/** Colours for the computer rows, skipping the one the agent took. */
		function freeColors(human, count) {
			const colors = [];
			for (let color = 0; color < 8 && colors.length < count; color += 1) if (color !== human) colors.push(color);
			return colors;
		}
		/** Read the table rows, synthesizing them from the flat fields when absent. */
		function slotsOf(spawn, count) {
			const stored = Array.isArray(spawn.players) ? spawn.players : null;
			if (stored === null) {
				const fallback = (name) => Number(SPAWN_DEFAULTS[name] ?? 0);
				const color = typeof spawn.color === "number" ? spawn.color : fallback("color");
				const ais = typeof spawn.ai_players === "number" ? spawn.ai_players : fallback("ai_players");
				const difficulty = typeof spawn.ai_difficulty === "number" ? spawn.ai_difficulty : fallback("ai_difficulty");
				const colors = freeColors(color, SLOT_ROWS);
				return Array.from({ length: count }, (_unused, index) => {
					if (index === 0) return {
						...emptySlot(0),
						country: 1,
						color
					};
					if (index <= ais) return {
						...emptySlot(index),
						type: "computer",
						color: colors[index - 1] ?? index,
						difficulty
					};
					return {
						...emptySlot(index),
						color: colors[index - 1] ?? index
					};
				});
			}
			return Array.from({ length: count }, (_unused, index) => ({
				...emptySlot(index),
				...stored[index] ?? {}
			}));
		}
		/** The kind id a stored slot currently reads as. */
		function kindOf(slot) {
			return SLOT_KINDS.find((kind) => kind.type === slot.type && (slot.type !== "computer" || kind.difficulty === slot.difficulty))?.id ?? "empty";
		}
		/** A dropdown that matches the surrounding DSH controls. */
		function Picker({ value, label, options, disabled, onChange }) {
			const [open, setOpen] = (0, react.useState)(false);
			return /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Menu, {
				open,
				onClose: () => {
					setOpen(false);
				},
				anchor: /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(_deepseek_ai_dsh_client_ui_primitives.Button, {
					variant: "ghost",
					size: "sm",
					disabled,
					onClick: () => {
						setOpen((next) => !next);
					},
					children: [label, /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.IconChevronDownOutlineRegular, {})]
				}),
				items: options.map((option) => ({
					id: option.id,
					label: option.label
				})),
				selectedId: value,
				onSelect: (id) => {
					onChange(id);
					setOpen(false);
				},
				dense: true,
				compact: true,
				portal: true
			});
		}
		/** Slot table: one row per seat, greyed out past what the map can hold. */
		function PlayerSlotsEditor({ slots, mapSlots, onChange }) {
			const usable = mapSlots === null || mapSlots.startingPoints === 0 ? SLOT_ROWS : Math.min(SLOT_ROWS, mapSlots.startingPoints);
			const positions = mapSlots !== null && mapSlots.waypoints.length > 0 ? mapSlots.waypoints : Array.from({ length: SLOT_ROWS }, (_unused, index) => index);
			const update = (index, patch) => {
				onChange(slots.map((slot, position) => position === index ? {
					...slot,
					...patch
				} : slot));
			};
			const cell = {
				padding: "4px 6px",
				textAlign: "left",
				verticalAlign: "middle"
			};
			const head = {
				...cell,
				fontWeight: 500,
				opacity: .7
			};
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("table", {
				style: {
					width: "100%",
					borderCollapse: "collapse",
					fontSize: 13
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("thead", { children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)("tr", { children: [
					"位置",
					"类型",
					"名字",
					"国家",
					"颜色",
					"队伍",
					"起始点"
				].map((label) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("th", {
					style: head,
					children: label
				}, label)) }) }), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("tbody", { children: slots.map((slot, index) => {
					const enabled = index < usable;
					const kind = kindOf(slot);
					const blocked = kind === "empty" || !enabled;
					const takenColors = new Set(slots.filter((other, position) => position !== index && other.type !== "empty").map((other) => other.color));
					const takenStarts = new Set(slots.filter((other, position) => position !== index && other.type !== "empty").map((other) => other.start));
					const colorOptions = COLOR_NAMES.map((label, value) => ({
						id: String(value),
						label
					})).filter((option) => !takenColors.has(Number(option.id)) || Number(option.id) === slot.color);
					const startOptions = positions.map((position) => ({
						id: String(position),
						label: `${position + 1} 号位`
					})).filter((option) => !takenStarts.has(Number(option.id)) || Number(option.id) === slot.start);
					return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("tr", {
						style: { opacity: enabled ? 1 : .4 },
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: index + 1
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Picker, {
									value: kind,
									label: SLOT_KINDS.find((option) => option.id === kind)?.label ?? "空",
									options: SLOT_KINDS,
									disabled: !enabled,
									onChange: (id) => {
										const next = SLOT_KINDS.find((option) => option.id === id) ?? SLOT_KINDS[4];
										update(index, {
											type: next.type,
											difficulty: next.difficulty
										});
									}
								})
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: kind === "agent" ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
									value: slot.name ?? "",
									placeholder: `玩家 ${index + 1}`,
									maxLength: 39,
									onChange: (event) => {
										update(index, { name: event.target.value });
									},
									style: cellInput
								}) : "—"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Picker, {
									value: String(slot.country),
									label: COUNTRY_NAMES[slot.country] ?? "—",
									options: COUNTRY_NAMES.map((label, value) => ({
										id: String(value),
										label
									})),
									disabled: blocked,
									onChange: (value) => {
										update(index, { country: Number(value) });
									}
								})
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Picker, {
									value: String(slot.color),
									label: COLOR_NAMES[slot.color] ?? "—",
									options: colorOptions,
									disabled: blocked,
									onChange: (value) => {
										update(index, { color: Number(value) });
									}
								})
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Picker, {
									value: String(slot.team),
									label: TEAM_NAMES[slot.team] ?? "—",
									options: TEAM_NAMES.map((label, value) => ({
										id: String(value),
										label
									})),
									disabled: blocked,
									onChange: (value) => {
										update(index, { team: Number(value) });
									}
								})
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
								style: cell,
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Picker, {
									value: String(slot.start),
									label: `${slot.start + 1} 号位`,
									options: startOptions,
									disabled: blocked,
									onChange: (value) => {
										update(index, { start: Number(value) });
									}
								})
							})
						]
					}, index);
				}) })]
			});
		}
		/**
		* The seat directories of a whole-match configuration.
		*
		* One row per agent slot, in seat order: the row index is the seat number the
		* preparation step writes into each directory.
		*/
		function MatchInstancesEditor({ instances, prepared, onEdit }) {
			const cell = {
				padding: "4px 6px",
				textAlign: "left",
				verticalAlign: "middle"
			};
			const head = {
				...cell,
				fontWeight: 500,
				opacity: .7
			};
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("table", {
				style: {
					width: "100%",
					borderCollapse: "collapse",
					fontSize: 13
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("thead", { children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)("tr", { children: [
					"席位",
					"目录",
					"服务端口",
					"准备状态"
				].map((label) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("th", {
					style: head,
					children: label
				}, label)) }) }), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("tbody", { children: instances.map((instance, index) => /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("tr", { children: [
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
						style: cell,
						children: index + 1
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
						style: cell,
						children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
							value: instance.target_dir ?? "",
							placeholder: "/mnt/d/Games/ra2yr-instances/inst-a",
							onChange: (event) => {
								onEdit(index, { target_dir: event.target.value });
							},
							style: cellInput
						})
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
						style: cell,
						children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
							value: instance.port === void 0 ? "" : String(instance.port),
							placeholder: String(PORT_BASE + index),
							onChange: (event) => {
								const raw = event.target.value.trim();
								onEdit(index, { port: raw === "" ? void 0 : Number(raw) });
							},
							style: {
								...cellInput,
								width: 90
							}
						})
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("td", {
						style: cell,
						children: prepared[index] === void 0 ? "—" : prepared[index].manifest === null ? "未准备" : prepared[index].manifest.valid ? "已准备" : "记录无效"
					})
				] }, index)) })]
			});
		}
		/** cnc-ddraw integer fields with defaults and limits. */
		const DISPLAY_INTS = [
			[
				"width",
				"渲染宽度",
				1280,
				640,
				8192
			],
			[
				"height",
				"渲染高度",
				720,
				480,
				8192
			],
			[
				"window_width",
				"窗口宽度",
				1280,
				320,
				8192
			],
			[
				"window_height",
				"窗口高度",
				720,
				320,
				8192
			]
		];
		/** cnc-ddraw switches. */
		const DISPLAY_BOOLS = [
			["windowed", "窗口化"],
			["border", "窗口边框"],
			["resizable", "可缩放"]
		];
		/** Cordis services this browser half needs. */
		const inject = [
			"slots",
			"connection",
			"sessions"
		];
		/** Read a nested object without trusting its shape. */
		function group(source, key) {
			const value = source[key];
			return typeof value === "object" && value !== null && !Array.isArray(value) ? value : {};
		}
		/**
		* Effective default for one display field. The window size falls back to the
		* render size, so its placeholder has to follow `width`/`height` rather than a
		* fixed pair of numbers.
		* @param key - display field name.
		* @param display - current display block.
		* @param fallback - the schema default for this field.
		* @returns the value the preparation step would use when the field is unset.
		*/
		function displayDefault(key, display, fallback) {
			const source = key === "window_width" ? "width" : key === "window_height" ? "height" : null;
			if (source === null) return fallback;
			const value = display[source];
			return typeof value === "number" ? value : fallback;
		}
		/** Cut a revision hash down to something a person can compare by eye. */
		function shortRevision(revision) {
			if (revision === null) return "—";
			return revision.length > 19 ? `${revision.slice(0, 19)}…` : revision;
		}
		/** One `label: value` row. */
		function Row({ label, value }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
				style: {
					display: "flex",
					gap: 12,
					padding: "2px 0",
					alignItems: "baseline"
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						minWidth: 104,
						opacity: .6,
						flex: "0 0 auto"
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						wordBreak: "break-all",
						fontSize: 12
					},
					children: value
				})]
			});
		}
		/** One labelled text or number field built from the primitive input. */
		function Field({ label, value, placeholder, numeric, onChange }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 4,
					flex: "1 1 200px",
					minWidth: 180
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						fontSize: 12,
						opacity: .65
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Input, {
					type: numeric === true ? "number" : "text",
					value,
					...placeholder === void 0 ? {} : { placeholder },
					onChange: (event) => {
						onChange(event.target.value);
					},
					style: { width: "100%" }
				})]
			});
		}
		/** A ranged field: slider for the common range, exact box for the rest. */
		function SliderField({ label, value, fallback, min, max, step = 1, onChange }) {
			const parsed = value.trim() === "" ? fallback : Number(value);
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 4,
					flex: "1 1 280px",
					minWidth: 240
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						fontSize: 12,
						opacity: .65
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
					style: {
						display: "flex",
						alignItems: "center",
						gap: 10
					},
					children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
						type: "range",
						min,
						max,
						step,
						value: Number.isFinite(parsed) ? parsed : fallback,
						onChange: (event) => {
							onChange(event.target.value);
						},
						style: {
							flex: 1,
							accentColor: "#3b82f6"
						}
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Input, {
						type: "number",
						step,
						value,
						placeholder: String(fallback),
						onChange: (event) => {
							onChange(event.target.value);
						},
						style: { width: 92 }
					})]
				})]
			});
		}
		/** A titled block that keeps related controls together. */
		function Panel({ title, hint, children }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("section", {
				style: {
					border: "1px solid rgba(128,128,128,0.25)",
					borderRadius: 10,
					padding: "12px 14px",
					display: "flex",
					flexDirection: "column",
					gap: 10
				},
				children: [
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("h3", {
						style: {
							margin: 0,
							fontSize: 13,
							fontWeight: 600
						},
						children: title
					}),
					hint === void 0 ? null : /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							fontSize: 12,
							opacity: .6
						},
						children: hint
					}),
					children
				]
			});
		}
		/**
		* The configuration card.
		* @param props - injected RPC face.
		* @returns the card, or a status line while loading or after a failure.
		*/
		function ConfigSection({ rpc }) {
			const [status, setStatus] = (0, react.useState)(null);
			const [mapSlots, setMapSlots] = (0, react.useState)(null);
			const [content, setContent] = (0, react.useState)({});
			const [draft, setDraft] = (0, react.useState)("");
			const [advanced, setAdvanced] = (0, react.useState)(false);
			const [showJson, setShowJson] = (0, react.useState)(false);
			const [error, setError] = (0, react.useState)(null);
			const [notice, setNotice] = (0, react.useState)(null);
			const [issues, setIssues] = (0, react.useState)([]);
			const [busy, setBusy] = (0, react.useState)(false);
			const [job, setJob] = (0, react.useState)(null);
			const [showStatus, setShowStatus] = (0, react.useState)(false);
			const [tab, setTab] = (0, react.useState)("match");
			const adopt = (0, react.useCallback)((next) => {
				setStatus(next);
				setContent(next.content ?? {});
				setDraft(next.content === null ? "" : `${JSON.stringify(next.content, null, 2)}\n`);
				setIssues([]);
			}, []);
			const load = (0, react.useCallback)(async () => {
				setBusy(true);
				try {
					const result = await rpc.call("/api", STATUS_METHOD, {});
					if (!result?.ok) throw new Error(result?.error?.message ?? "配置读取失败");
					adopt(result.value);
					setError(null);
				} catch (cause) {
					setError(cause instanceof Error ? cause.message : String(cause));
				} finally {
					setBusy(false);
				}
			}, [adopt, rpc]);
			(0, react.useEffect)(() => {
				load();
			}, [load]);
			const mapPath = typeof content.map_file === "string" ? content.map_file : "";
			(0, react.useEffect)(() => {
				let active = true;
				setMapSlots(null);
				if (mapPath === "") return void 0;
				const timer = setTimeout(() => {
					rpc.call("/api", MAP_METHOD, { path: mapPath }).then((result) => {
						if (active && result.ok) setMapSlots(result.value);
					}).catch(() => {});
				}, 250);
				return () => {
					active = false;
					clearTimeout(timer);
				};
			}, [rpc, mapPath]);
			(0, react.useEffect)(() => {
				if (job?.state !== "running") return void 0;
				let active = true;
				let polling = false;
				const timer = setInterval(() => {
					if (polling) return;
					polling = true;
					rpc.call("/api", PREPARE_STATUS_METHOD, {}).then((result) => {
						if (!active || !result?.ok) return;
						const next = result.value;
						setJob(next);
						if (next.state !== "running") load();
					}).catch(() => {}).finally(() => {
						polling = false;
					});
				}, 500);
				return () => {
					active = false;
					clearInterval(timer);
				};
			}, [
				job?.state,
				load,
				rpc
			]);
			(0, react.useEffect)(() => {
				setDraft(`${JSON.stringify(content, null, 2)}\n`);
			}, [content]);
			/** Set or delete one nested key, cloning only the path being changed. */
			const setAt = (path, value) => {
				setContent((previous) => {
					const next = structuredClone(previous);
					let cursor = next;
					for (const key of path.slice(0, -1)) {
						const child = cursor[key];
						if (typeof child !== "object" || child === null || Array.isArray(child)) cursor[key] = {};
						cursor = cursor[key];
					}
					const last = path[path.length - 1] ?? "";
					if (value === void 0) delete cursor[last];
					else cursor[last] = value;
					return next;
				});
			};
			const writeSlots = (next) => {
				const rows = next.map((slot) => ({ ...slot }));
				while (rows.length > 1 && rows[rows.length - 1].type === "empty") rows.pop();
				rows[0] = {
					...rows[0],
					type: "agent"
				};
				setAt(["spawn", "players"], rows);
				for (const key of [
					"color",
					"ai_players",
					"ai_difficulty"
				]) setAt(["spawn", key], void 0);
			};
			const numberAt = (path, raw) => {
				if (raw.trim() === "") {
					setAt(path, void 0);
					return;
				}
				const parsed = Number(raw);
				setAt(path, Number.isFinite(parsed) ? parsed : raw);
			};
			/** Leave the JSON view without losing edits: parse it back into the form. */
			const toggleJsonView = () => {
				if (showJson) try {
					const parsed = JSON.parse(draft);
					if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return;
					setContent(parsed);
				} catch {
					return;
				}
				setShowJson((value) => !value);
			};
			const switchBackend = (backend) => {
				setContent((previous) => {
					const next = structuredClone(previous);
					next.display = backend === "source" ? { backend } : {
						...group(previous, "display"),
						backend
					};
					return next;
				});
			};
			const prepare = (0, react.useCallback)(async () => {
				if (status === null) return;
				if (!window.confirm("准备会按配置重写对应的游戏目录，并要求游戏已关闭。继续？")) return;
				setBusy(true);
				setNotice(null);
				try {
					const result = await rpc.call("/api", PREPARE_METHOD, {});
					if (!result?.ok) {
						setError(result?.error?.message ?? "无法开始准备");
						return;
					}
					const value = result.value;
					setError(null);
					if (value.skipped === true) {
						setNotice("配置与地图都没变，已跳过准备");
						return;
					}
					setJob(value.job ?? null);
					if (!value.accepted) {
						setNotice("已有准备任务在运行");
						return;
					}
					setNotice(value.scope === "spawn" ? "只有对局设置变了，正在重写 spawn.ini" : `已开始准备（${value.mode}）`);
				} catch (cause) {
					setError(cause instanceof Error ? cause.message : String(cause));
				} finally {
					setBusy(false);
				}
			}, [rpc, status]);
			const save = (0, react.useCallback)(async () => {
				if (status === null) return;
				setBusy(true);
				setNotice(null);
				setIssues([]);
				try {
					let payload = content;
					if (showJson) try {
						const parsed = JSON.parse(draft);
						if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
							setError("草稿必须是 JSON 对象");
							return;
						}
						payload = parsed;
					} catch (cause) {
						setError(`草稿不是合法 JSON：${cause instanceof Error ? cause.message : String(cause)}`);
						return;
					}
					const result = await rpc.call("/api", SAVE_METHOD, {
						content: payload,
						baseRevision: status.revision
					});
					if (!result?.ok) {
						setError(result?.error?.message ?? "保存失败");
						setIssues(result?.error?.details?.issues ?? []);
						return;
					}
					const value = result.value;
					setError(null);
					const mode = value.prepare.reason === null ? value.prepare.mode : `${value.prepare.mode}：${value.prepare.reason}`;
					setNotice(`已保存，修订 ${shortRevision(value.revision)}；准备模式 ${mode}`);
					await load();
				} catch (cause) {
					setError(cause instanceof Error ? cause.message : String(cause));
				} finally {
					setBusy(false);
				}
			}, [
				content,
				draft,
				load,
				rpc,
				showJson,
				status
			]);
			const spawn = group(content, "spawn");
			const playerRows = slotsOf(spawn, SLOT_ROWS);
			const instances = Array.isArray(content.instances) ? content.instances : null;
			const poolRoot = typeof content.instances_root === "string" ? content.instances_root : null;
			const agentRows = playerRows.filter((slot) => slot.type === "agent");
			/** Edit one seat directory, extending the list when the row is new. */
			const writeInstance = (index, patch) => {
				const next = (instances ?? []).map((item) => ({ ...item }));
				while (next.length <= index) next.push({});
				next[index] = {
					...next[index],
					...patch
				};
				setAt(["instances"], next);
			};
			/** Use a directory pool: seat i is `<root>/inst-<i+1>`, derived from the slot table. */
			const enablePool = () => {
				const current = typeof content.target_dir === "string" ? content.target_dir : "";
				setAt(["instances_root"], current === "" ? "" : current.replace(/\/[^/]+\/?$/, ""));
				for (const key of [
					"target_dir",
					"seat",
					"instances"
				]) setAt([key], void 0);
			};
			const disablePool = () => {
				setAt(["instances_root"], void 0);
			};
			/** Turn this single-instance document into a whole-match one. */
			const enableMatch = () => {
				const current = typeof content.target_dir === "string" ? content.target_dir : "";
				setAt(["instances"], Array.from({ length: Math.max(1, agentRows.length) }, (_unused, index) => index === 0 && current !== "" ? { target_dir: current } : {}));
				for (const key of ["target_dir", "seat"]) setAt([key], void 0);
			};
			/** Go back to the single-directory shape, keeping the first seat's path. */
			const disableMatch = () => {
				const first = instances?.[0]?.target_dir;
				setAt(["instances"], void 0);
				if (typeof first === "string" && first !== "") setAt(["target_dir"], first);
			};
			/** A new seat takes the first empty row plus a directory; both grow together. */
			const addSeat = () => {
				const free = playerRows.findIndex((slot) => slot.type === "empty");
				if (free < 0) return;
				writeSlots(playerRows.map((slot, index) => index === free ? {
					...slot,
					type: "agent"
				} : slot));
				writeInstance(agentRows.length, {});
			};
			/** Only the last seat is removable, so seat numbers keep matching their rows. */
			const removeLastSeat = () => {
				if (agentRows.length <= 1) return;
				let last = -1;
				playerRows.forEach((slot, index) => {
					if (slot.type === "agent") last = index;
				});
				if (last < 0) return;
				writeSlots(playerRows.map((slot, index) => index === last ? {
					...slot,
					type: "empty"
				} : slot));
				const next = (instances ?? []).slice(0, -1);
				setAt(["instances"], next.length === 0 ? [{}] : next);
			};
			const slotsMismatch = mapSlots !== null && !slotsMatchMap(playerRows, mapSlots.waypoints);
			const display = group(content, "display");
			const backend = typeof display.backend === "string" ? display.backend : "source";
			const manifest = status?.manifest ?? null;
			/** Text shown for one integer field: the stored value, or empty for default. */
			const intValue = (source, key) => source[key] === void 0 ? "" : String(source[key]);
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("section", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 14,
					fontSize: 13,
					maxWidth: 900
				},
				children: [
					/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("header", {
						style: {
							display: "flex",
							alignItems: "baseline",
							gap: 10,
							flexWrap: "wrap"
						},
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("h2", {
								style: {
									margin: 0,
									fontSize: 16,
									fontWeight: 600
								},
								children: "RA2YR 配置"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
								style: {
									fontSize: 12,
									opacity: .65
								},
								children: status === null ? "读取中…" : `${status.ready.startReady ? "已准备" : status.ready.configLoadable ? "已配置，未准备" : "配置不完整"}${manifest?.exists === true ? ` · ${manifest.fileCount ?? 0} 个文件` : ""} · 修订 ${shortRevision(status.revision)}`
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
								variant: "ghost",
								size: "sm",
								onClick: () => {
									setShowStatus((value) => !value);
								},
								children: showStatus ? "收起详情" : "详情"
							})
						]
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							fontSize: 12,
							opacity: .6
						},
						children: "编辑本机配置文件；派生文件（spawn.ini、ddraw.ini、RA2MD.INI 的显示字段）由准备步骤重写，保存不会触发准备。"
					}),
					error !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							color: "#e5484d"
						},
						children: error
					}),
					notice !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							color: "#30a46c"
						},
						children: notice
					}),
					issues.length > 0 && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("ul", {
						style: {
							margin: 0,
							paddingLeft: 18,
							color: "#e5484d"
						},
						children: issues.map((issue) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("li", { children: issue.path === "" ? issue.message : `${issue.path}：${issue.message}` }, `${issue.path}:${issue.code}:${issue.message}`))
					}),
					job !== null && job.state !== "idle" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
						title: "准备任务",
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(PrepareProgressView, {
								progress: job.progress,
								state: job.state
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "状态",
								value: `${job.state}${job.exitCode === null ? "" : `（退出码 ${job.exitCode}）`}${job.durationMs === null ? "" : `，用时 ${Math.round(job.durationMs / 1e3)} 秒`}`
							}),
							job.message !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "说明",
								value: job.message
							}),
							job.stdout !== "" && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "输出",
								value: job.stdout.slice(-600)
							}),
							job.stderr !== "" && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "错误",
								value: job.stderr.slice(-600)
							})
						]
					}),
					status !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [showStatus && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
						title: "当前状态",
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "配置文件",
								value: status.path
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "来源",
								value: status.origin === "env" ? "RA2YR_GAME_CONFIG" : "仓库默认路径"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "修订",
								value: shortRevision(status.revision)
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "修改时间",
								value: status.mtimeMs === null ? "—" : new Date(status.mtimeMs).toLocaleString()
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "可读取",
								value: status.ready.configLoadable ? "是" : "否"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "可启动",
								value: status.ready.startReady ? "是" : "否"
							}),
							status.parseError !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "解析错误",
								value: status.parseError
							}),
							status.instances.length > 1 && status.instances.map((instance, index) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: `席位 ${index + 1}`,
								value: `${instance.targetDir}（${instance.manifest === null ? "未准备" : instance.manifest.valid ? "已准备" : "记录无效"}）`
							}, `${instance.targetDir}:${index}`)),
							manifest !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "准备记录",
								value: manifest.exists ? `${manifest.valid ? "有效" : "无效"}（${manifest.fileCount ?? 0} 个文件，启动器${manifest.launcherExists ? "存在" : "缺失"}）` : "不存在"
							})
						]
					}), showJson ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("textarea", {
						spellCheck: false,
						value: draft,
						onChange: (event) => {
							setDraft(event.target.value);
						},
						style: {
							width: "100%",
							minHeight: 340,
							fontFamily: "ui-monospace, monospace",
							fontSize: 12,
							lineHeight: 1.5,
							padding: 10,
							boxSizing: "border-box",
							borderRadius: 8
						}
					}) : /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
						role: "tablist",
						"aria-label": "设置分区",
						style: {
							display: "flex",
							gap: 4,
							borderBottom: "1px solid rgba(128,128,128,0.2)"
						},
						children: FORM_TABS.map(([id, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
							type: "button",
							role: "tab",
							id: `ra2yr-tab-${id}`,
							"aria-selected": tab === id,
							"aria-controls": "ra2yr-form-panel",
							onClick: () => {
								setTab(id);
							},
							style: {
								appearance: "none",
								background: "none",
								cursor: "pointer",
								fontSize: 13,
								border: "none",
								marginBottom: -1,
								padding: "6px 10px",
								borderBottom: tab === id ? "2px solid #3b82f6" : "2px solid transparent",
								color: "inherit",
								opacity: tab === id ? 1 : .65,
								fontWeight: tab === id ? 600 : 400
							},
							children: label
						}, id))
					}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						role: "tabpanel",
						id: "ra2yr-form-panel",
						"aria-labelledby": `ra2yr-tab-${tab}`,
						style: {
							display: "flex",
							flexDirection: "column",
							gap: 14
						},
						children: [
							tab === "match" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
								/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Panel, {
									title: "席位目录",
									hint: instances === null ? "当前是单实例配置：本文件只描述一个游戏目录。" : "每个 agent 槽位对应一个目录，列表顺序就是席位顺序；端口缺省从基端口递增。",
									children: poolRoot !== null ? /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label: "目录池根路径",
											value: poolRoot,
											placeholder: "/mnt/d/Games/ra2yr-instances",
											onChange: (value) => {
												setAt(["instances_root"], value);
											}
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
											style: {
												margin: 0,
												fontSize: 12,
												opacity: .7
											},
											children: agentRows.length === 0 ? "先在上方把至少一个槽位设为 Agent。" : `席位依次使用${Array.from({ length: agentRows.length }, (_unused, index) => ` inst-${index + 1}`).join("、")}；只准备并启动本局涉及的目录，其余不动。`
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
											style: {
												display: "flex",
												gap: 8
											},
											children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
												variant: "ghost",
												size: "sm",
												onClick: disablePool,
												children: "改回单实例"
											})
										})
									] }) : instances === null ? /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
										style: {
											display: "flex",
											gap: 8,
											alignItems: "center",
											flexWrap: "wrap"
										},
										children: [
											/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
												style: {
													fontSize: 12,
													opacity: .7
												},
												children: "目录在「高级配置 → 路径」里填写；多个目录打同一局时改在这里。"
											}),
											/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
												variant: "outline",
												size: "sm",
												onClick: enableMatch,
												children: "改为多席位对局"
											}),
											/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
												variant: "outline",
												size: "sm",
												onClick: enablePool,
												children: "改为目录池"
											})
										]
									}) : /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)(MatchInstancesEditor, {
											instances,
											prepared: status?.instances ?? [],
											onEdit: writeInstance
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
											style: {
												display: "flex",
												gap: 8,
												flexWrap: "wrap"
											},
											children: [
												/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
													variant: "outline",
													size: "sm",
													onClick: addSeat,
													children: "添加席位"
												}),
												/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
													variant: "ghost",
													size: "sm",
													disabled: instances.length <= 1,
													onClick: removeLastSeat,
													children: "删除末位"
												}),
												/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
													variant: "ghost",
													size: "sm",
													onClick: disableMatch,
													children: "改回单实例"
												})
											]
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("p", {
											style: {
												margin: 0,
												fontSize: 12,
												opacity: .6
											},
											children: [
												"席位 ",
												Math.min(instances.length, agentRows.length),
												" 个目录对应 ",
												agentRows.length,
												" 个 agent； 两者必须一致。保存后点「准备游戏」会依次准备所有目录。"
											]
										})
									] })
								}),
								/* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
									title: "玩家槽位",
									hint: mapSlots === null || mapSlots.startingPoints === 0 ? "还没读到地图的出生点数量，先按 8 个槽位显示。" : `这张地图能放 ${mapSlots.startingPoints} 名玩家；超出的行置灰。`,
									children: [slotsMismatch && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
										role: "alert",
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 8,
											alignItems: "center"
										},
										children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
											style: { color: "#e5484d" },
											children: "已有玩家超出地图容量或出生点无效，准备前请调整。"
										}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
											variant: "outline",
											size: "sm",
											onClick: () => {
												writeSlots(fitSlotsToMap(playerRows, mapSlots.waypoints));
											},
											children: "清空超额槽位并重排出生点"
										})]
									}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)(PlayerSlotsEditor, {
										slots: playerRows,
										mapSlots,
										onChange: writeSlots
									})]
								}),
								/* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
									title: "对局",
									hint: "未填写的字段使用准备脚本的默认值。",
									children: [
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
											style: {
												display: "flex",
												flexWrap: "wrap",
												gap: 12
											},
											children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
												label: "玩家名",
												value: typeof spawn.name === "string" ? spawn.name : "",
												placeholder: String(SPAWN_DEFAULTS.name),
												onChange: (value) => {
													setAt(["spawn", "name"], value);
												}
											})
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
											style: {
												display: "flex",
												flexWrap: "wrap",
												gap: 12
											},
											children: SPAWN_SLIDERS.map(([key, label, fallback, low, high, step]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(SliderField, {
												label: `${label}（${low}–${high}）`,
												value: intValue(spawn, key),
												fallback,
												min: low,
												max: high,
												...step === void 0 ? {} : { step },
												onChange: (value) => {
													numberAt(["spawn", key], value);
												}
											}, key))
										}),
										/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
											style: {
												display: "grid",
												gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
												gap: "8px 16px"
											},
											children: SPAWN_BOOLS.map(([key, label, fallback]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Checkbox, {
												label,
												checked: spawn[key] === void 0 ? fallback : spawn[key] === true,
												onChange: (next) => {
													setAt(["spawn", key], next);
												}
											}, key))
										}),
										advanced && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
											style: {
												display: "flex",
												flexWrap: "wrap",
												gap: 12
											},
											children: SPAWN_ADVANCED_INTS.map(([key, label, low, high]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
												numeric: true,
												label: `${label}（${low}–${high}）`,
												value: intValue(spawn, key),
												placeholder: String(SPAWN_DEFAULTS[key]),
												onChange: (value) => {
													numberAt(["spawn", key], value);
												}
											}, key))
										})
									]
								})
							] }),
							tab === "map" && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Panel, {
								title: "地图",
								hint: "选择只修改草稿；请先保存，再准备游戏。",
								children: /* @__PURE__ */ (0, react_jsx_runtime.jsx)(MapSelector, {
									rpc,
									directory: typeof content.maps_dir === "string" ? content.maps_dir : "",
									mapPath,
									onDirectoryChange: (value) => {
										setAt(["maps_dir"], value === "" ? void 0 : value);
									},
									onSelect: (value) => {
										setAt(["map_file"], value);
									}
								})
							}),
							tab === "display" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Panel, {
								title: "显示",
								children: backend === "cnc-ddraw" ? /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
									style: {
										display: "flex",
										flexWrap: "wrap",
										gap: 12
									},
									children: DISPLAY_INTS.map(([key, label, fallback, low, high]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
										numeric: true,
										label: `${label}（${low}–${high}）`,
										value: intValue(display, key),
										placeholder: String(displayDefault(key, display, fallback)),
										onChange: (value) => {
											numberAt(["display", key], value);
										}
									}, key))
								}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
									style: {
										display: "grid",
										gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))",
										gap: "8px 16px"
									},
									children: DISPLAY_BOOLS.map(([key, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Checkbox, {
										label,
										checked: display[key] !== false,
										onChange: (next) => {
											setAt(["display", key], next);
										}
									}, key))
								})] }) : /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
									style: {
										margin: 0,
										opacity: .7
									},
									children: "当前沿用安装目录的显示设置。窗口化与分辨率需要切换到 cnc-ddraw 后端，展开高级配置后修改后端。"
								})
							}), advanced && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
								title: "显示（高级）",
								children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
									style: {
										display: "flex",
										alignItems: "center",
										gap: 8
									},
									children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
										style: {
											fontSize: 12,
											opacity: .65
										},
										children: "后端"
									}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("select", {
										value: backend,
										onChange: (event) => {
											switchBackend(event.target.value);
										},
										children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("option", {
											value: "source",
											children: "source（沿用安装目录）"
										}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("option", {
											value: "cnc-ddraw",
											children: "cnc-ddraw（窗口化）"
										})]
									})]
								}), backend === "cnc-ddraw" && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
									label: "cnc-ddraw 归档路径",
									value: typeof display.archive === "string" ? display.archive : "",
									onChange: (value) => {
										setAt(["display", "archive"], value);
									}
								})]
							}), /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(Panel, {
								title: "路径",
								children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
									style: {
										display: "flex",
										flexWrap: "wrap",
										gap: 12
									},
									children: PATH_FIELDS.filter(([key]) => !((instances !== null || poolRoot !== null) && key === "target_dir")).map(([key, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
										label,
										value: typeof content[key] === "string" ? content[key] : "",
										onChange: (value) => {
											setAt([key], value);
										}
									}, key))
								}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
									style: {
										margin: 0,
										fontSize: 12,
										opacity: .6
									},
									children: "改路径不会迁移已准备的目录；windows_python 会被准备脚本拼进命令执行，改前确认来源可信。"
								})]
							})] })] })
						]
					})] })] }),
					/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("footer", {
						style: {
							display: "flex",
							alignItems: "center",
							gap: 8,
							flexWrap: "wrap",
							borderTop: "1px solid rgba(128,128,128,0.2)",
							paddingTop: 12
						},
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
								variant: "ghost",
								size: "sm",
								onClick: () => {
									setAdvanced((value) => !value);
								},
								children: advanced ? "收起高级配置" : "展开高级配置"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
								variant: "ghost",
								size: "sm",
								onClick: toggleJsonView,
								children: showJson ? "表单视图" : "JSON 视图"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
								style: {
									display: "flex",
									gap: 8,
									marginLeft: "auto"
								},
								children: [
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
										variant: "outline",
										size: "sm",
										disabled: busy,
										onClick: () => {
											load();
										},
										children: busy ? "处理中…" : "重新读取"
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
										variant: "outline",
										size: "sm",
										disabled: busy || status === null || job?.state === "running" || slotsMismatch,
										onClick: () => {
											prepare();
										},
										children: job?.state === "running" ? "准备中…" : "准备游戏"
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
										variant: "primary",
										size: "sm",
										disabled: busy || status === null,
										onClick: () => {
											save();
										},
										children: "保存"
									})
								]
							})
						]
					})
				]
			});
		}
		/**
		* Mode toggle for one battle session, rendered beside the permission control.
		* @param props - the session it belongs to and the RPC face.
		* @returns the button, or nothing outside a battle session.
		*/
		function ReviewToggle({ sessionId, rpc, presetOf, subscribe }) {
			const [state, setState] = (0, react.useState)(null);
			const [preset, setPreset] = (0, react.useState)(() => presetOf());
			const [busy, setBusy] = (0, react.useState)(false);
			const [error, setError] = (0, react.useState)(null);
			(0, react.useEffect)(() => {
				setPreset(presetOf());
				return subscribe(() => {
					setPreset(presetOf());
				});
			}, [presetOf, subscribe]);
			const refresh = (0, react.useCallback)(async () => {
				const result = await rpc.call("/api", STATE_METHOD, { sessionId });
				if (result?.ok) setState(result.value);
			}, [rpc, sessionId]);
			(0, react.useEffect)(() => {
				refresh();
			}, [refresh]);
			const toggle = (0, react.useCallback)(async () => {
				if (state === null) return;
				setBusy(true);
				try {
					const result = await rpc.call("/api", GRANT_METHOD, {
						sessionId,
						review: !state.review
					});
					setError(result?.ok ? null : `${result?.error?.code ?? "error"}`);
					await refresh();
				} finally {
					setBusy(false);
				}
			}, [
				refresh,
				rpc,
				sessionId,
				state
			]);
			if (state === null || preset !== "ra2yr") return null;
			if (error !== null) return /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
				variant: "ghost",
				size: "sm",
				disabled: true,
				children: `失败:${error}`
			});
			return /* @__PURE__ */ (0, react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.Button, {
				variant: "ghost",
				size: "sm",
				disabled: busy,
				onClick: () => {
					toggle();
				},
				title: state.live ? state.review ? "当前为复盘模式，点击恢复对战" : "当前为对战模式，点击放开编辑工具" : "会话空闲：选择会记账，下一轮生效",
				children: state.review ? "复盘" : "对战"
			});
		}
		/**
		* Register the settings card.
		* @param ctx - browser plugin context carrying slots and the RPC connection.
		*/
		function apply(ctx) {
			const connection = ctx.get("connection");
			if (connection === void 0) return;
			const sessions = ctx.get("sessions");
			const presetOf = (sessionId) => {
				const value = (sessions?.list.getSnapshot().byId[sessionId])?.projectionValues?.agentPreset;
				return typeof value === "string" ? value : void 0;
			};
			ctx.slots.inject("conversation.input.left", () => ctx.slots.register({
				name: "conversation.input.left",
				id: "ra2yr-review",
				order: 10,
				inject: (sessionId) => ({
					sessionId,
					rpc: connection.rpc,
					presetOf: () => presetOf(sessionId),
					subscribe: (listener) => sessions?.list.subscribe(listener) ?? (() => {})
				})
			}, ReviewToggle));
			ctx.slots.inject("settings.section", () => ctx.slots.register({
				name: "settings.section",
				id: SECTION_ID,
				order: 40,
				label: () => "RA2YR 配置",
				inject: () => ({ rpc: connection.rpc })
			}, ConfigSection));
		}
		//#endregion
		exports.apply = apply;
		exports.inject = inject;
		return module.exports;
	}
});

//# sourceMappingURL=client.js.map