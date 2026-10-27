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
		* Read-only for now: the page shows which file the checkout uses, its revision
		* and whether the prepared instance is usable. Data comes through DSH's own
		* authenticated `/api` bridge, so the page carries no credential of its own.
		*
		* The types here are a deliberate local mirror: importing the host module would
		* pull `node:fs` into the browser bundle.
		*
		* @module dsh-ra2yr-agent/client
		*/
		/** Endpoint the host registers for one read-only snapshot. */
		const STATUS_METHOD = "ra2yr-config/status";
		/** Page label and section identity. */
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
			const [error, setError] = (0, react.useState)(null);
			const [busy, setBusy] = (0, react.useState)(false);
			const load = (0, react.useCallback)(async () => {
				setBusy(true);
				try {
					const result = await rpc.call("/api", STATUS_METHOD, {});
					if (!result?.ok) throw new Error(result?.error?.message ?? "配置读取失败");
					setStatus(result.value);
					setError(null);
				} catch (cause) {
					setError(cause instanceof Error ? cause.message : String(cause));
				} finally {
					setBusy(false);
				}
			}, [rpc]);
			(0, react.useEffect)(() => {
				load();
			}, [load]);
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
						children: [/* @__PURE__ */ (0, react_jsx_runtime.jsx)("h2", {
							style: {
								margin: 0,
								fontSize: 15
							},
							children: "游戏配置"
						}), /* @__PURE__ */ (0, react_jsx_runtime.jsx)("button", {
							type: "button",
							disabled: busy,
							onClick: () => {
								load();
							},
							children: busy ? "读取中…" : "刷新"
						})]
					}),
					/* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							opacity: .7
						},
						children: "只读取本机配置；本页暂不支持修改，改动仍需编辑文件后重新准备。"
					}),
					error !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)("p", {
						style: {
							margin: 0,
							color: "#c0392b"
						},
						children: error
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
							label: "存在",
							value: status.exists ? "是" : "否"
						}),
						/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
							label: "修订",
							value: shortRevision(status.revision)
						}),
						/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
							label: "大小",
							value: status.size === null ? "—" : `${status.size} 字节`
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
						manifest !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsxs)(react_jsx_runtime.Fragment, { children: [
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "准备记录",
								value: manifest.path
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "记录状态",
								value: manifest.exists ? `${manifest.valid ? "有效" : "无效"}（${manifest.fileCount ?? 0} 个文件）` : "不存在"
							}),
							/* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "启动器",
								value: manifest.launcherExists ? "存在" : "缺失"
							}),
							manifest.error !== null && /* @__PURE__ */ (0, react_jsx_runtime.jsx)(Row, {
								label: "记录问题",
								value: manifest.error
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
				label: () => "红警配置",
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