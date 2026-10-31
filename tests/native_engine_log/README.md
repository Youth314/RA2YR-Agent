# Native 日志独立测试

仅编译 [日志器](../../vendor/ra2yrcpp/src/native_log.cpp) 和本目录测试，无 protobuf、游戏 SDK、网络依赖，不构建整个引擎。需要 C++17 编译器、线程库及 CMake 3.16 以上；也可直接使用 g++。

在仓库根目录执行，最后一个参数必须是尚不存在的绝对目录。测试只创建自己的输出目录，不删除历史或运行游戏，产物保留便于检查。

离线测试套件已包含同一检查：有 C++ 编译器时编译运行，否则明确跳过。

```bash
python3 -m unittest discover -s tests -p test_native_engine_log.py -v
```

```bash
cmake -S tests/native_engine_log -B build/tmp/native-engine-log-cmake
cmake --build build/tmp/native-engine-log-cmake
build/tmp/native-engine-log-cmake/native_engine_log_test "$PWD/build/tmp/native-engine-log-test-$(date +%s%N)"
```

```bash
mkdir -p build/tmp/native-engine-log
g++ -std=c++17 -Wall -Wextra -Werror -pthread \
  -I vendor/ra2yrcpp/src tests/native_engine_log/native_log_test.cpp \
  vendor/ra2yrcpp/src/native_log.cpp \
  -o build/tmp/native-engine-log/native_engine_log_test
build/tmp/native-engine-log/native_engine_log_test "$PWD/build/tmp/native-engine-log-test-$(date +%s%N)"
```

覆盖 1024 条容量/溢出/FIFO/环绕、多生产者争用与丢失计数、调用线程零堆分配、UTC 与 schema 字段、96 字节及带点标识、参数/错误正文无入口、命令白名单、四文件轮转、总配额及历史保留、配额锁争用、重复实例拒绝、路径逃逸/链接拒绝（POSIX）、HOME 缺失、默认查询摘要及诊断阶段、正常后台排空。stdout 仅输出两条可供独立 JSON 解析器验证的样例；stderr 包含预期失败策略告警和测试结果。

Windows 可以交叉编译独立测试，但本测试不证明 DLL loader-lock、真实 Windows 路径/权限、异常游戏进程退出或独立 unload 的运行行为。[日志说明](../../vendor/ra2yrcpp/NATIVE_LOG.md) 定义生命周期和证据边界。
