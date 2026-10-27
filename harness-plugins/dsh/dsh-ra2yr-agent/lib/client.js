window.__ModuleLoader__.load({
	id: "dsh-ra2yr-agent",
	factory: (require) => {
		var module = { exports: {} };
		var exports = module.exports;
		Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
		let react = require("react");
		let react_jsx_runtime = require("react/jsx-runtime");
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
		* Field rules mirror `prepare_game.py` and `game_display.py`, but only for the
		* shape the page renders; anything about paths existing or digests matching
		* stays with the preparation step.
		*
		* The types here are a deliberate local mirror: importing the host module would
		* pull `node:fs` into the browser bundle.
		*
		* @module dsh-ra2yr-agent/client
		*/
		/** Endpoints the host registers. */
		const STATUS_METHOD = "ra2yr-config/status";
		const SAVE_METHOD = "ra2yr-config/save";
		const PREPARE_METHOD = "ra2yr-config/prepare";
		const PREPARE_STATUS_METHOD = "ra2yr-config/prepare-status";
		/** Section identity shown in the settings navigation. */
		const SECTION_ID = "ra2yr-config";
		/** Path fields; editable, but only a re-prepared directory picks them up. */
		const PATH_FIELDS = [
			["source_dir", "游戏源目录"],
			["target_dir", "准备目标目录"],
			["spawner_archive", "出生程序归档"],
			["map_file", "地图文件"],
			["artifacts_dir", "引擎产物目录"],
			["windows_python", "Windows Python"]
		];
		/** `prepare_game.SPAWN_SETTINGS` integer fields. */
		const SPAWN_INTS = [
			[
				"color",
				"颜色",
				0,
				8
			],
			[
				"ai_players",
				"AI 玩家数",
				0,
				7
			],
			[
				"ai_difficulty",
				"AI 难度",
				0,
				2
			],
			[
				"credits",
				"初始资金",
				0,
				1e5
			],
			[
				"game_speed",
				"游戏速度（越大越慢）",
				0,
				6
			],
			[
				"unit_count",
				"初始单位数",
				0,
				100
			],
			[
				"tech_level",
				"科技等级",
				0,
				10
			],
			[
				"seed",
				"随机种子",
				0,
				2147483647
			]
		];
		/** `prepare_game.SPAWN_SETTINGS` boolean fields. */
		const SPAWN_BOOLS = [
			["short_game", "短局"],
			["crates", "箱子"],
			["mcv_redeploy", "基地车可回收"],
			["multi_engineer", "多工程师"],
			["build_off_ally", "盟友基地建造"],
			["bases", "初始基地"],
			["superweapons", "超级武器"],
			["harvester_truce", "矿车停战"],
			["bridge_destroy", "桥可摧毁"],
			["allies_allowed", "允许结盟"]
		];
		/** cnc-ddraw integer fields, with their defaults. */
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
		/** cnc-ddraw boolean fields. */
		const DISPLAY_BOOLS = [
			["windowed", "窗口化"],
			["border", "窗口边框"],
			["resizable", "可缩放"]
		];
		/** Cordis services this browser half needs. */
		const inject = ["slots", "connection"];
		/** Read a nested object without trusting its shape. */
		function group(source, key) {
			const value = source[key];
			return typeof value === "object" && value !== null && !Array.isArray(value) ? value : {};
		}
		/** Cut a revision hash down to something a person can compare by eye. */
		function shortRevision(revision) {
			if (revision === null) return "—";
			return revision.length > 19 ? `${revision.slice(0, 19)}…` : revision;
		}
		/** One "label: value" row. */
		function Row({ label, value }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
				style: {
					display: "flex",
					gap: 12,
					padding: "2px 0"
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						minWidth: 116,
						opacity: .65
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: { wordBreak: "break-all" },
					children: value
				})]
			});
		}
		/** One labelled text input. */
		function Field({ label, value, onChange }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 2,
					minWidth: 200,
					flex: "1 1 200px"
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: {
						fontSize: 12,
						opacity: .7
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
					type: "text",
					value,
					onChange: (event) => {
						onChange(event.target.value);
					},
					style: {
						fontFamily: "monospace",
						fontSize: 12,
						padding: 4
					}
				})]
			});
		}
		/** One labelled checkbox. */
		function Toggle({ label, checked, onChange }) {
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
				style: {
					display: "flex",
					alignItems: "center",
					gap: 6,
					minWidth: 150
				},
				children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("input", {
					type: "checkbox",
					checked,
					onChange: (event) => {
						onChange(event.target.checked);
					}
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: { fontSize: 12 },
					children: label
				})]
			});
		}
		/**
		* The configuration card.
		* @param props - injected RPC face.
		* @returns the card, or a status line while loading or after a failure.
		*/
		function ConfigSection({ rpc }) {
			const [status, setStatus] = (0, react.useState)(null);
			const [content, setContent] = (0, react.useState)({});
			const [draft, setDraft] = (0, react.useState)("");
			const [showJson, setShowJson] = (0, react.useState)(false);
			const [error, setError] = (0, react.useState)(null);
			const [notice, setNotice] = (0, react.useState)(null);
			const [issues, setIssues] = (0, react.useState)([]);
			const [busy, setBusy] = (0, react.useState)(false);
			const [job, setJob] = (0, react.useState)(null);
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
			(0, react.useEffect)(() => {
				if (job?.state !== "running") return void 0;
				const timer = setInterval(() => {
					rpc.call("/api", PREPARE_STATUS_METHOD, {}).then((result) => {
						if (!result?.ok) return;
						const next = result.value;
						setJob(next);
						if (next.state !== "running") load();
					});
				}, 1500);
				return () => {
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
					if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) setContent(parsed);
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
				if (!window.confirm("准备会按配置重写目标目录，并要求游戏已关闭。继续？")) return;
				setBusy(true);
				setNotice(null);
				try {
					const result = await rpc.call("/api", PREPARE_METHOD, {});
					if (!result?.ok) {
						setError(result?.error?.message ?? "无法开始准备");
						return;
					}
					const value = result.value;
					setJob(value.job);
					setError(null);
					setNotice(value.accepted ? `已开始准备（${value.mode}）` : "已有准备任务在运行");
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
			const display = group(content, "display");
			const backend = typeof display.backend === "string" ? display.backend : "source";
			const manifest = status?.manifest ?? null;
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("section", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 10,
					fontSize: 13
				},
				children: [
					/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						style: {
							display: "flex",
							alignItems: "center",
							gap: 12
						},
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("h2", {
								style: {
									margin: 0,
									fontSize: 15
								},
								children: "RA2YR 配置"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
								type: "button",
								disabled: busy,
								onClick: () => {
									load();
								},
								children: busy ? "处理中…" : "重新读取"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
								type: "button",
								disabled: busy || status === null,
								onClick: () => {
									save();
								},
								children: "保存"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
								type: "button",
								disabled: busy || status === null || job?.state === "running",
								onClick: () => {
									prepare();
								},
								children: job?.state === "running" ? "准备中…" : "准备游戏"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
								type: "button",
								onClick: toggleJsonView,
								children: showJson ? "表单视图" : "JSON 视图"
							})
						]
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							opacity: .7
						},
						children: "编辑本机配置文件；派生文件（spawn.ini、ddraw.ini、RA2MD.INI 的显示字段）由准备步骤重写，保存不会触发准备。"
					}),
					error !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							color: "#c0392b"
						},
						children: error
					}),
					notice !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							color: "#1e8449"
						},
						children: notice
					}),
					issues.length > 0 && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("ul", {
						style: {
							margin: 0,
							paddingLeft: 18,
							color: "#c0392b"
						},
						children: issues.map((issue) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)("li", { children: issue.path === "" ? issue.message : `${issue.path}：${issue.message}` }, `${issue.path}:${issue.code}:${issue.message}`))
					}),
					job !== null && job.state !== "idle" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
						style: {
							backgroundColor: "#8881",
							padding: 8,
							borderRadius: 6,
							fontSize: 12
						},
						children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "准备任务",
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
					status !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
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
						manifest !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
							label: "准备记录",
							value: manifest.exists ? `${manifest.valid ? "有效" : "无效"}（${manifest.fileCount ?? 0} 个文件，启动器${manifest.launcherExists ? "存在" : "缺失"}）` : "不存在"
						}),
						showJson ? /* @__PURE__ */ (0, react_jsx_runtime.jsx)("textarea", {
							spellCheck: false,
							value: draft,
							onChange: (event) => {
								setDraft(event.target.value);
							},
							style: {
								width: "100%",
								minHeight: 320,
								fontFamily: "monospace",
								fontSize: 12,
								lineHeight: 1.5,
								padding: 8,
								boxSizing: "border-box"
							}
						}) : /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("fieldset", {
								style: {
									border: "1px solid #8884",
									padding: 10,
									borderRadius: 6
								},
								children: [
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("legend", {
										style: {
											fontSize: 12,
											opacity: .8
										},
										children: "路径"
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 10
										},
										children: PATH_FIELDS.map(([key, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label,
											value: typeof content[key] === "string" ? content[key] : "",
											onChange: (value) => {
												setAt([key], value);
											}
										}, key))
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
										style: {
											margin: "8px 0 0",
											fontSize: 12,
											opacity: .7
										},
										children: "改路径不会迁移已准备的目录；windows_python 会被准备脚本拼进命令执行，改前确认来源可信。"
									})
								]
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("fieldset", {
								style: {
									border: "1px solid #8884",
									padding: 10,
									borderRadius: 6
								},
								children: [
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("legend", {
										style: {
											fontSize: 12,
											opacity: .8
										},
										children: "对局（spawn.ini）"
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 10
										},
										children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label: "玩家名",
											value: typeof spawn.name === "string" ? spawn.name : "",
											onChange: (value) => {
												setAt(["spawn", "name"], value);
											}
										}), SPAWN_INTS.map(([key, label, low, high]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label: `${label}（${low}–${high}）`,
											value: spawn[key] === void 0 ? "" : String(spawn[key]),
											onChange: (value) => {
												numberAt(["spawn", key], value);
											}
										}, key))]
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 8,
											marginTop: 8
										},
										children: SPAWN_BOOLS.map(([key, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Toggle, {
											label,
											checked: spawn[key] === true,
											onChange: (next) => {
												setAt(["spawn", key], next);
											}
										}, key))
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
										style: {
											margin: "8px 0 0",
											fontSize: 12,
											opacity: .7
										},
										children: "未填写的字段由准备脚本使用默认值；布尔值必须是真正的开关，写成 1 或 “On” 会被拒绝。"
									})
								]
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("fieldset", {
								style: {
									border: "1px solid #8884",
									padding: 10,
									borderRadius: 6
								},
								children: [
									/* @__PURE__ */ (0, react_jsx_runtime.jsx)("legend", {
										style: {
											fontSize: 12,
											opacity: .8
										},
										children: "显示（RA2MD.INI 与 ddraw）"
									}),
									/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("label", {
										style: {
											display: "flex",
											alignItems: "center",
											gap: 8
										},
										children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
											style: {
												fontSize: 12,
												opacity: .7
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
									}),
									backend === "cnc-ddraw" && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, react_jsx_runtime.jsxs)("div", {
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 10,
											marginTop: 8
										},
										children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label: "后归档路径",
											value: typeof display.archive === "string" ? display.archive : "",
											onChange: (value) => {
												setAt(["display", "archive"], value);
											}
										}), DISPLAY_INTS.map(([key, label, fallback, low, high]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Field, {
											label: `${label}（${low}–${high}）`,
											value: display[key] === void 0 ? String(fallback) : String(display[key]),
											onChange: (value) => {
												numberAt(["display", key], value);
											}
										}, key))]
									}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("div", {
										style: {
											display: "flex",
											flexWrap: "wrap",
											gap: 8,
											marginTop: 8
										},
										children: DISPLAY_BOOLS.map(([key, label]) => /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Toggle, {
											label,
											checked: display[key] !== false,
											onChange: (next) => {
												setAt(["display", key], next);
											}
										}, key))
									})] })
								]
							})
						] })
					] })
				]
			});
		}
		/**
		* Register the settings card.
		* @param ctx - browser plugin context carrying slots and the RPC connection.
		*/
		function apply(ctx) {
			const connection = ctx.get("connection");
			if (connection === void 0) return;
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