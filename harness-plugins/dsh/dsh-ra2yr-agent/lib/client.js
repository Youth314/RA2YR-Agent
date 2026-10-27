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
		* The page reads a snapshot through DSH's authenticated `/api` bridge and edits
		* the raw JSON in place. Saving is explicit: the draft is posted with the
		* revision it was based on, so a file changed by someone else is refused
		* instead of overwritten. Preparation itself stays a separate step — saving a
		* file must not start a multi-gigabyte directory rewrite.
		*
		* The types here are a deliberate local mirror: importing the host module would
		* pull `node:fs` into the browser bundle.
		*
		* @module dsh-ra2yr-agent/client
		*/
		/** Endpoints the host registers. */
		const STATUS_METHOD = "ra2yr-config/status";
		const SAVE_METHOD = "ra2yr-config/save";
		/** Section identity shown in the settings navigation. */
		const SECTION_ID = "ra2yr-config";
		/** Cordis services this browser half needs. */
		const inject = ["slots", "connection"];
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
						minWidth: 96,
						opacity: .65
					},
					children: label
				}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("span", {
					style: { wordBreak: "break-all" },
					children: value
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
			const [draft, setDraft] = (0, react.useState)("");
			const [error, setError] = (0, react.useState)(null);
			const [notice, setNotice] = (0, react.useState)(null);
			const [issues, setIssues] = (0, react.useState)([]);
			const [busy, setBusy] = (0, react.useState)(false);
			const adopt = (0, react.useCallback)((next) => {
				setStatus(next);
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
			const save = (0, react.useCallback)(async () => {
				if (status === null) return;
				setBusy(true);
				setNotice(null);
				setIssues([]);
				try {
					let content;
					try {
						content = JSON.parse(draft);
					} catch (cause) {
						setError(`草稿不是合法 JSON：${cause instanceof Error ? cause.message : String(cause)}`);
						return;
					}
					const result = await rpc.call("/api", SAVE_METHOD, {
						content,
						baseRevision: status.revision
					});
					if (!result?.ok) {
						setError(result?.error?.message ?? "保存失败");
						setIssues(result?.error?.details?.issues ?? []);
						return;
					}
					const value = result.value;
					setError(null);
					setNotice(`已保存，修订 ${shortRevision(value.revision)}`);
					await load();
				} catch (cause) {
					setError(cause instanceof Error ? cause.message : String(cause));
				} finally {
					setBusy(false);
				}
			}, [
				draft,
				load,
				rpc,
				status
			]);
			const manifest = status?.manifest ?? null;
			return /* @__PURE__ */ (0, react_jsx_runtime.jsxs)("section", {
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 8,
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
						/* @__PURE__ */ (0, react_jsx_runtime.jsx)("textarea", {
							spellCheck: false,
							value: draft,
							onChange: (event) => {
								setDraft(event.target.value);
							},
							style: {
								width: "100%",
								minHeight: 220,
								fontFamily: "monospace",
								fontSize: 12,
								lineHeight: 1.5,
								padding: 8,
								boxSizing: "border-box"
							}
						})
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