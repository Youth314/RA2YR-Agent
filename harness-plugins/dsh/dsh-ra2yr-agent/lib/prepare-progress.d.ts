/** Browser-safe preparation phases and the stdout progress protocol. */
export declare const PREPARE_STEP_INFO: {
    readonly inputs: {
        readonly title: "校验准备输入";
        readonly description: "检查配置、归档、源码和引擎产物。";
    };
    readonly verify: {
        readonly title: "校验现有游戏目录";
        readonly description: "核对文件摘要和硬链接，保护已有文件。";
    };
    readonly display: {
        readonly title: "生成显示配置";
        readonly description: "计算分辨率、窗口及显示后端配置。";
    };
    readonly process_check: {
        readonly title: "检查游戏进程";
        readonly description: "确认目标游戏已关闭，无法确认时停止准备。";
    };
    readonly deploy: {
        readonly title: "部署游戏文件";
        readonly description: "比较文件，只替换需要更新的内容。";
    };
    readonly record: {
        readonly title: "写入准备清单";
        readonly description: "记录文件摘要与来源，供下次校验使用。";
    };
};
export declare const PREPARE_DETAIL_LABELS: {
    readonly vendor: "正在核验源码与来源信息";
    readonly scan_resources: "正在发现游戏资源文件";
};
export type PrepareStepId = keyof typeof PREPARE_STEP_INFO;
export type PrepareDetailId = keyof typeof PREPARE_DETAIL_LABELS;
export type PrepareStepState = 'pending' | 'running' | 'succeeded' | 'failed';
export interface PrepareStep {
    id: PrepareStepId;
    state: PrepareStepState;
    durationMs: number | null;
}
export interface PrepareProgress {
    steps: PrepareStep[];
    detail: PrepareDetailId | null;
}
/** Only list work that this mode performs; settings-only updates omit full verification. */
export declare function prepareStageOrder(mode: 'create' | 'update', scope?: 'full' | 'spawn'): PrepareStepId[];
/** Consume a bounded line stream without treating arbitrary log text as progress. */
export declare class PrepareProgressTracker {
    #private;
    constructor(stages?: readonly PrepareStepId[]);
    snapshot(): PrepareProgress;
    push(chunk: string): void;
    finish(state: 'succeeded' | 'failed' | 'timeout'): PrepareProgress;
}
