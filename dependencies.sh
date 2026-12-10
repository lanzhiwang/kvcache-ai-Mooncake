#!/bin/bash
# ▲ Shebang(释伴行): 必须位于脚本第 1 行第 1 列.
#   作用: 告诉操作系统内核使用 `/bin/bash` 解释器来执行此脚本, 而不是 `/bin/sh`(如 dash),
#   因为本脚本使用了 `[[ ... ]]`、数组、`${VAR:-...}`、`&>/dev/null` 等 Bash 扩展语法.

# Copyright 2024 KVCache.AI
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

set -e # Exit immediately if a command exits with a non-zero status
set -x

# ==============================================================================
# 1. 终端颜色定义(ANSI 转义序列)
# ==============================================================================
# 语法说明: 在 Bash 中, `VAR="value"` 定义普通字符串变量(等号两侧不能有空格).
# `\033`(或 `\e`)是 ESC 字符的八进制表示, `[0;32m` 等控制终端前景色, 配合 `echo -e` 生效.
GREEN="\033[0;32m"  # 绿色: 用于输出成功提示、检测到的系统信息等
BLUE="\033[0;34m"   # 蓝色: 用于输出分节标题
YELLOW="\033[0;33m" # 黄色: 用于输出警告、提示或可选信息
RED="\033[0;31m"    # 红色: 用于输出错误信息
NC="\033[0m"        # No Color(重置颜色): 恢复终端默认颜色, 避免后续所有输出都染色

# ==============================================================================
# 2. 全局配置变量
# ==============================================================================
# 语法说明: `$(cmd)` 是命令替换(Command Substitution), 执行括号内的命令并将标准输出赋值给变量.
# 业务含义: 记录执行脚本时的当前工作目录作为仓库根目录(后续切换目录后还能切回来).
REPO_ROOT=$(pwd)
# ++ pwd
# + REPO_ROOT=/workspace

# 语法说明: `${VAR:-"default"}` 是 Bash 参数扩展(Parameter Expansion):
#   如果环境变量 `GITHUB_PROXY` 未设置或为空字符串, 则使用默认值 `"https://github.com"`; 否则保留原值.
# 业务含义: 允许国内用户通过 `GITHUB_PROXY=https://ghproxy.com/https://github.com ./dependencies.sh` 加速 GitHub 克隆.
GITHUB_PROXY=${GITHUB_PROXY:-"https://github.com"}
# GITHUB_PROXY=https://github.com

# 业务含义: 指定脚本要安装的 Go 语言目标版本号.
GOVER=1.26.9

# 语法说明: `${OS_RELEASE_FILE:-/etc/os-release}`, 未指定时默认读取标准的 `/etc/os-release`.
# 业务含义: 允许测试或容器环境通过环境变量覆写系统发行版描述文件路径.
OS_RELEASE_FILE=${OS_RELEASE_FILE:-/etc/os-release}
# OS_RELEASE_FILE=/etc/os-release

# ==============================================================================
# 3. 辅助工具函数定义
# ==============================================================================

# 函数: 打印分节标题
# 语法说明: `func_name() { ... }` 是标准的 POSIX/Bash 函数定义方式.
# `echo -e`: 开启反斜杠转义解析, 使 `\n`(换行)和 `\033`(颜色码)生效.
# `$1`: 代表传递给该函数的第 1 个位置参数.
print_section() {
    echo -e "\n${BLUE}=== $1 ===${NC}"
}

# 函数: 打印成功消息(带绿色对勾)
print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

# 函数: 打印错误消息并立即终止脚本
# `exit 1`: 以非零状态码(1)退出当前脚本进程. 在 Unix/Linux 惯例中, 0 表示成功, 非 0 表示失败.
print_error() {
    echo -e "${RED}✗ ERROR: $1${NC}"
    exit 1
}

# 函数: 检查上一条命令是否执行成功
# 语法说明: `$?` 是一个特殊变量, 保存上一条前台命令的退出状态码(Exit Status).
# `[ $? -ne 0 ]`: `[` 是 `test` 命令的别名(内部方括号前后必须有空格), `-ne` 表示整数"不等于"(not equal).
# 业务含义: 用于没有开启 `set -e` 时手动做关键步骤的错误拦截, 失败则打印传入的提示并退出.
check_success() {
    if [ $? -ne 0 ]; then
        print_error "$1"
    fi
}

# 函数: 检测系统是否安装了 ScaleFabric SHCA(shca-tools)驱动包
# 业务背景: ScaleFabric SHCA 自带 libibverbs 头文件和动态库, 如果再装发行版自带的 libibverbs-dev/rdma-core-devel 会产生文件冲突.
has_shca_tools() {
    # 语法说明: `command -v cmd` 用于检测命令是否存在(比 `which` 更便携、符合 POSIX);
    # `>/dev/null 2>&1`: 将标准输出(1)重定向到黑洞 `/dev/null`, 并将标准错误(2)重定向到标准输出(1), 实现完全静默执行.
    if command -v dpkg-query >/dev/null 2>&1; then
        # Debian/Ubuntu 系: 查询 `shca-tools` 包的精确状态, 仅输出 `${Status}` 字段.
        # 注意单引号 `'${Status}'` 防止 Bash 提前展开它, 原封不动传给 dpkg-query.
        # `|` 管道将输出传给 `grep -q`(`-q` 表示静默模式, 只返回匹配与否的退出码 0/1, 不打印文本).
        dpkg-query -W -f='${Status}' shca-tools 2>/dev/null | grep -q "install ok installed"
        # `return $?` 将管道最后一条命令(即 grep)的退出码作为函数返回值.
        return $?
    fi
    if command -v rpm >/dev/null 2>&1; then
        # RHEL/CentOS/Kylin 等 RPM 系: `rpm -q` 查询指定包是否安装, 已安装返回 0, 未安装返回 1.
        rpm -q shca-tools >/dev/null 2>&1
        return $?
    fi
    # 如果既没有 dpkg-query 也没有 rpm, 返回 1(表示未检测到, 逻辑假).
    return 1
}

# 函数: 安全地从 `/etc/os-release` 文件中读取指定 key 的值
# 为什么不直接 `source /etc/os-release`?
# 因为直接 `source` 会执行文件中的所有内容(存在安全风险, 且可能污染当前脚本的环境变量如 `NAME`、`VERSION` 等). 用 `awk` 解析更安全、干净.
read_os_release_value() {
    # `local` 关键字声明局部变量, 作用域仅限于当前函数内部, 避免污染全局命名空间.
    local key="$1"
    # 语法说明:
    #   `-F=`: 指定 awk 的字段分隔符为等号 `=`.
    #   `-v key="$key"`: 把 Bash 变量 `$key` 安全传入 awk 内部变量 `key`.
    #   awk 脚本逻辑(单引号内由 awk 解析):
    #     1. `$1 == key`: 匹配第 1 列(等号左侧)正好等于目标 key 的行.
    #     2. `value = $0`: 取整行内容(防止 value 本身包含 `=` 时被 `$2` 截断).
    #     3. `sub(/^[^=]*=/, "", value)`: 将第一个 `=` 及之前的内容替换为空, 得到等号右侧的值.
    #     4. `gsub(/^"|"$/, "", value)`: 去掉首尾可能存在的双引号(如 `ID="ubuntu"` -> `ubuntu`).
    #     5. `print value; exit`: 打印结果并立即退出 awk, 避免重复读取后续行.
    awk -F= -v key="$key" '
        $1 == key {
            value = $0
            sub(/^[^=]*=/, "", value)
            gsub(/^"|"$/, "", value)
            print value
            exit
        }
    ' "$OS_RELEASE_FILE"
}

# 函数: 检测当前操作系统发行版和版本号
detect_os() {
    # `[ -f "$OS_RELEASE_FILE" ]`: `-f` 判断路径是否存在且为普通文件.
    # 给变量加双引号 `"$OS_RELEASE_FILE"` 是 Bash 最佳实践, 防止路径含空格或为空时语法报错.
    if [ -f "$OS_RELEASE_FILE" ]; then
        ID=$(read_os_release_value ID)
        VERSION_ID=$(read_os_release_value VERSION_ID)
        # `tr '[:upper:]' '[:lower:]'`: 将所有大写字母转换为小写(如 `Ubuntu` -> `ubuntu`),
        # 这样后续分支判断时无需考虑大小写差异.
        OS=$(echo "$ID" | tr '[:upper:]' '[:lower:]')
        OS_VERSION=$VERSION_ID
    elif [ -f /etc/redhat-release ]; then
        # 兼容极少数没有 `/etc/os-release` 的老版本 RedHat/CentOS 系统
        OS="centos"
    else
        print_error "Cannot detect OS. Supported OS: Ubuntu, Debian, CentOS, RHEL, Rocky, AlmaLinux, EulerOS, openEuler, and Kylin."
    fi
    # + '[' -f /etc/os-release ']'
    # ++ read_os_release_value ID
    # + ID=ubuntu
    # ++ read_os_release_value VERSION_ID
    # + VERSION_ID=22.04
    # + OS=ubuntu
    # + OS_VERSION=22.04

    # `${OS_VERSION:-unknown}`: 如果未获取到版本号, 则回退显示为 `unknown`.
    echo -e "${GREEN}Detected OS: $OS ${OS_VERSION:-unknown}${NC}"
}

# ==============================================================================
# 4. 权限检查与命令行参数解析
# ==============================================================================

# 检查当前用户是否为 root(UID 为 0).
# 语法说明: `$(id -u)` 获取当前用户的数字 UID; `-ne 0` 表示不等于 0.
# 业务含义: 安装系统软件包、写入 `/usr/local` 均需要管理员权限, 提前拦截可避免执行到一半报错.
if [ $(id -u) -ne 0 ]; then
    print_error "Require root permission, try sudo ./dependencies.sh"
fi
# ++ id -u
# + '[' 0 -ne 0 ']'

# 初始化命令行开关默认值(Bash 中没有原生布尔类型, 通常用字符串 `"true"` / `"false"` 表示)
SKIP_CONFIRM=false
INSTALL_SPDK=false

# 语法说明: `"$@"` 代表传递给脚本的所有命令行参数, 加上双引号能保留含空格的参数不被拆散.
# 遍历所有参数, 通过 `case` 进行模式匹配.
for arg in "$@"; do
    case $arg in
    -y | --yes)
        # 匹配 `-y` 或 `--yes`(`|` 在 case 中表示"或"): 跳过交互确认, 适合 CI/自动化部署.
        SKIP_CONFIRM=true
        ;;
    --with-spdk)
        # 启用 SPDK 编译安装(用于 NVMe-oF 存储支持).
        INSTALL_SPDK=true
        ;;
    -h | --help)
        # 打印帮助文档并以状态码 0 正常退出.
        echo -e "${YELLOW}Mooncake Dependencies Installer${NC}"
        echo -e "Usage: ./dependencies.sh [OPTIONS]"
        echo -e "\nOptions:"
        echo -e "  -y, --yes       Skip confirmation and install all dependencies"
        echo -e "  --with-spdk     Install SPDK for NVMe-oF support"
        echo -e "  -h, --help      Show this help message and exit"
        exit 0
        ;;
    esac
done
# + SKIP_CONFIRM=true

# ==============================================================================
# 5. 欢迎信息与交互式确认
# ==============================================================================
echo -e "${YELLOW}Mooncake Dependencies Installer${NC}"
echo -e "This script will install all required dependencies for Mooncake."
echo -e "The following components will be installed:"
echo -e "  - System packages (build tools, libraries)"
echo -e "  - Git submodules (pybind11)"
echo -e "  - Go $GOVER"

if [ "$INSTALL_SPDK" = true ]; then
    echo -e "  - SPDK (for NVMe-oF support)"
fi
# + '[' false = true ']'

echo # 输出一个空行

# 如果未传入 `-y`/`--yes`, 则向用户询问确认
# 语法说明: `[ "$SKIP_CONFIRM" = false ]` 字符串比较(注意 `=` 两边必须留空格).
if [ "$SKIP_CONFIRM" = false ]; then
    # `read` 参数详解:
    #   `-p "..."`: 在读取前显示提示语(不换行).
    #   `-n 1`: 只读取 1 个字符后立即返回, 无需用户按回车键(若直接按回车则读取为空字符串).
    #   `-r`: 禁止反斜杠 `\` 转义字符.
    #   未指定变量名时, 输入内容默认存入内置变量 `$REPLY`.
    read -p "Do you want to continue? [Y/n] " -n 1 -r
    echo # 因为 `-n 1` 不会输出换行, 这里手动补一个换行让终端排版整洁
    # 语法说明: `[[ ... ]]` 是 Bash 增强条件测试语法, 支持 `=~` 正则表达式匹配!
    #   `^[Yy]$` 匹配单个 `Y` 或 `y`.
    #   `!` 表示逻辑非; `&&` 表示逻辑与.
    #   整体逻辑: 如果既不是 y/Y, 又不是直接按回车(空字符串), 则视为取消安装并退出.
    if [[ ! $REPLY =~ ^[Yy]$ ]] && [[ ! $REPLY = "" ]]; then
        echo -e "${YELLOW}Installation cancelled.${NC}"
        exit 0
    fi
fi
# + '[' true = false ']'

# 调用前面定义的 OS 检测函数, 填充 `$OS` 和 `$OS_VERSION` 全局变量
detect_os
# OS=ubuntu
# OS_VERSION=22.04

# ==============================================================================
# 6. 更新软件源索引(Package Cache Update)
# ==============================================================================
print_section "Updating package lists"
if [ "$OS" = "ubuntu" ] || [ "$OS" = "debian" ]; then
    # Debian/Ubuntu 系刷新 APT 软件源元数据
    apt-get update
    check_success "Failed to update package lists"
elif [ "$OS" = "centos" ] || [ "$OS" = "rhel" ] || [ "$OS" = "rocky" ] || [ "$OS" = "almalinux" ] || [ "$OS" = "euleros" ] || [ "$OS" = "openeuler" ] || [ "$OS" = "kylin" ]; then
    # RHEL 系软件源准备:
    # 1. 安装 `dnf-plugins-core`(提供 `config-manager` 子命令)和 `epel-release`(提供许多开发库如 glog、hiredis 等).
    #    语法说明: `cmd || true` 表示即使命令失败(例如某些系统没有 epel-release 包)也返回成功状态 0, 防止脚本中断.
    yum install -y dnf-plugins-core epel-release || true
    # 2. 尝试启用 PowerTools(CentOS 8/Rocky 8)或 CRB(CodeReady Builder, RHEL 9/Rocky 9/Alma 9)仓库,
    #    因为部分 `-devel` 开发包(如 ninja-build 等)位于该扩展源中.
    #    `cmd1 || cmd2 || true`: 依次尝试启用, 都不存在也忽略错误继续.
    yum config-manager --set-enabled powertools || yum config-manager --set-enabled crb || true
    # 3. 清理旧缓存并重建元数据缓存
    yum clean all
    yum makecache
    check_success "Failed to update package lists"
else
    print_error "Unsupported OS: $OS"
fi

# ==============================================================================
# 7. 安装系统依赖包(编译工具链与 C/C++ 核心依赖库)
# ==============================================================================
print_section "Installing system packages"
echo -e "${YELLOW}This may take a few minutes...${NC}"

if [ "$OS" = "ubuntu" ] || [ "$OS" = "debian" ]; then
    # 语法说明: 使用反斜杠 `\` 进行跨行续写, 将所有包名存入单个字符串 `SYSTEM_PACKAGES` 中.
    # 注意: 双引号内的换行和多个空格在后续不加引号展开 `$SYSTEM_PACKAGES` 时, 会被 Bash 自动分词(Word Splitting).
    # 业务说明: 包含编译工具(build-essential/cmake/ninja/patchelf/pkg-config)、RDMA(libibverbs-dev)、
    #           RPC/序列化(gRPC/protobuf/msgpack/jsoncpp/yaml-cpp)、存储/网络(liburing/hiredis/zmq/curl)、
    #           性能/工具库(jemalloc/zstd/xxhash/unwind/numa/asio/cli11/boost/python3-dev)及 glibc 相关包.
    SYSTEM_PACKAGES="build-essential \
                     cmake \
                     ninja-build \
                     git \
                     wget \
                     unzip \
                     libibverbs-dev \
                     libgoogle-glog-dev \
                     libjsoncpp-dev \
                     libunwind-dev \
                     libnuma-dev \
                     libpython3-dev \
                     libboost-all-dev \
                     libssl-dev \
                     libgrpc-dev \
                     libgrpc++-dev \
                     libprotobuf-dev \
                     libyaml-cpp-dev \
                     protobuf-compiler-grpc \
                     libcurl4-openssl-dev \
                     libhiredis-dev \
                     liburing-dev \
                     libjemalloc-dev \
                     libmsgpack-dev \
                     libzmq3-dev \
                     libzstd-dev \
                     libasio-dev \
                     libxxhash-dev \
                     libcli11-dev \
                     pkg-config \
                     patchelf \
                     libc6-dev \
                     libc-bin"

    # ScaleFabric SHCA (shca-tools) 自带定制版 libibverbs 头文件/库:
    # 安装发行版 libibverbs-dev 会与其产生文件冲突;
    # 同时 libboost-all-dev 会间接依赖 OpenMPI/libfabric, 进而拉取发行版 ibverbs 导致冲突.
    if has_shca_tools; then
        # 语法说明: 通过管道将包列表传给 `sed 's/old/new/g'` 进行全局字符串替换:
        # 1. 将 `libibverbs-dev` 替换为空(即剔除该包);
        # 2. 将 `libboost-all-dev` 降级替换为仅含基础头的 `libboost-dev`, 绕过 OpenMPI/ibverbs 依赖链.
        SYSTEM_PACKAGES=$(echo $SYSTEM_PACKAGES | sed 's/libibverbs-dev//g')
        SYSTEM_PACKAGES=$(echo $SYSTEM_PACKAGES | sed "s/libboost-all-dev/libboost-dev/g")
        echo -e "${GREEN}shca-tools package detected. Adjusting system packages accordingly; build with -DUSE_SHCA=ON to enable SHCA support.${NC}"
    fi
    # + has_shca_tools
    # + command -v dpkg-query
    # + dpkg-query -W '-f=${Status}' shca-tools
    # + grep -q 'install ok installed'
    # + return 1

    # 兼容 Ubuntu 26.04+ 与旧版本 Ubuntu(如 22.04)的 msgpack 打包差异:
    # 从 Ubuntu 26.04 起, `libmsgpack-dev` 变为仅含 C 接口的 `libmsgpack-c-dev` 过渡包,
    # C++ 头文件 `msgpack.hpp` 被拆分到 `libmsgpack-cxx-dev`; 而 Ubuntu 22.04 没有该包, 直接由 `libmsgpack-dev` 提供.
    # 语法说明: `apt-cache show` 检查仓库中是否存在该包, 存在(返回 0)则追加到安装列表.
    if apt-cache show libmsgpack-cxx-dev >/dev/null 2>&1; then
        SYSTEM_PACKAGES="$SYSTEM_PACKAGES libmsgpack-cxx-dev"
    fi
    # + apt-cache show libmsgpack-cxx-dev

    # 语法说明: 这里特意不给 `$SYSTEM_PACKAGES` 加双引号!
    # 利用 Bash 的自动分词特性, 将长字符串拆分为一个个独立的包名参数传给 `apt-get install -y`.
    apt-get install -y $SYSTEM_PACKAGES
    # + apt-get install -y build-essential cmake ninja-build git wget unzip libibverbs-dev libgoogle-glog-dev libjsoncpp-dev libunwind-dev libnuma-dev libpython3-dev libboost-all-dev libssl-dev libgrpc-dev libgrpc++-dev libprotobuf-dev libyaml-cpp-dev protobuf-compiler-grpc libcurl4-openssl-dev libhiredis-dev liburing-dev libjemalloc-dev libmsgpack-dev libzmq3-dev libzstd-dev libasio-dev libxxhash-dev libcli11-dev pkg-config patchelf libc6-dev libc-bin

    check_success "Failed to install system packages"

elif [ "$OS" = "centos" ] || [ "$OS" = "rhel" ] || [ "$OS" = "rocky" ] || [ "$OS" = "almalinux" ] || [ "$OS" = "euleros" ] || [ "$OS" = "openeuler" ]; then
    # RHEL 系软件源包列表说明:
    # - `@development`: DNF/YUM 的软件组语法(等价于 Development Tools 组, 包含 gcc/g++/make 等).
    # - `boost1.78-devel`: EPEL 源中提供较新版本 Boost(1.78)的开发包.
    # - `rdma-core-devel`、`pkgconf-pkg-config`、`elfutils-libelf-devel` 等为 RHEL 系对应的包名.
    SYSTEM_PACKAGES="@development \
                     cmake \
                     ninja-build \
                     git \
                     wget \
                     rdma-core-devel \
                     glog-devel \
                     gflags-devel \
                     jsoncpp-devel \
                     libunwind-devel \
                     numactl-devel \
                     python3-devel \
                     boost1.78-devel \
                     openssl-devel \
                     protobuf-devel \
                     yaml-cpp-devel \
                     libcurl-devel \
                     hiredis-devel \
                     liburing-devel \
                     jemalloc-devel \
                     msgpack-devel \
                     zeromq-devel \
                     libzstd-devel \
                     pkgconf-pkg-config \
                     elfutils-libelf-devel \
                     patchelf  \
                     xxhash-devel \
                     libbsd-devel"

    # RHEL 系上同样的 SHCA 冲突处理: 检测到 shca-tools 时剔除 `rdma-core-devel`.
    if has_shca_tools; then
        SYSTEM_PACKAGES=$(echo $SYSTEM_PACKAGES | sed 's/rdma-core-devel//g')
        echo -e "${GREEN}shca-tools package detected. Skipping rdma-core-devel (provided by shca-tools).${NC}"
    fi

    yum install -y $SYSTEM_PACKAGES
    check_success "Failed to install system packages"
    # TENT CLI 需要 CLI11 头文件; 但部分 RHEL 衍生版源里没有打包 `cli11-devel`,
    # 因此单独安装并用 `|| echo ...` 降级为黄色警告, 不阻塞主流程.
    yum install -y cli11-devel || echo -e "${YELLOW}cli11-devel is not available; install CLI11 headers manually to build the TENT CLI.${NC}"

elif [ "$OS" = "kylin" ]; then
    # 麒麟操作系统(Kylin)适配: 使用通用 `boost-devel`(无 EPEL 的 boost1.78), 且移除了 zeromq-devel.
    SYSTEM_PACKAGES="@development \
                     cmake \
                     ninja-build \
                     git \
                     wget \
                     rdma-core-devel \
                     glog-devel \
                     gflags-devel \
                     jsoncpp-devel \
                     libunwind-devel \
                     numactl-devel \
                     python3-devel \
                     boost-devel \
                     openssl-devel \
                     protobuf-devel \
                     yaml-cpp-devel \
                     libcurl-devel \
                     hiredis-devel \
                     liburing-devel \
                     jemalloc-devel \
                     msgpack-devel \
                     libzstd-devel \
                     pkgconf-pkg-config \
                     elfutils-libelf-devel \
                     patchelf  \
                     xxhash-devel \
                     libbsd-devel"

    # 麒麟系统额外仓库(Kylin EPKL)URL 自动探测逻辑:
    # 语法说明: `[ -z "${KYLIN_EPKL_URL:-}" ]` 判断变量是否为空(`-z` = zero length).
    # 允许用户通过外部环境变量 `KYLIN_EPKL_URL` 手动指定仓库地址, 未指定时自动解析.
    if [ -z "${KYLIN_EPKL_URL:-}" ]; then
        KYLIN_NKVERS_OUTPUT=""
        # `nkvers` 是麒麟系统特有的版本查询工具, 先检测命令是否存在
        if command -v nkvers >/dev/null 2>&1; then
            KYLIN_NKVERS_OUTPUT=$(nkvers 2>/dev/null)
        fi

        # 从 `nkvers` 输出中用扩展正则(`sed -nE`)提取类似 `V10` 的主版本号:
        #   `-n` 禁止默认打印, `-E` 启用扩展正则, `/p` 仅打印匹配成功的行, `head -n 1` 只取第 1 行.
        #   若未匹配到, 则用 `${KYLIN_VERSION:-$OS_VERSION}` 回退到 `/etc/os-release` 中的版本号.
        KYLIN_VERSION=${KYLIN_VERSION:-$(printf '%s\n' "$KYLIN_NKVERS_OUTPUT" | sed -nE 's/.*release[[:space:]]+(V[0-9]+).*/\1/p' | head -n 1)}
        KYLIN_VERSION=${KYLIN_VERSION:-$OS_VERSION}
        # 确保版本号以大写 `V` 开头(如将 `10` 规范化为 `V10`)
        case "$KYLIN_VERSION" in
        V*) ;;                                       # 已经以 V 开头, 不做处理
        [0-9]*) KYLIN_VERSION="V${KYLIN_VERSION}" ;; # 以数字开头, 补上前缀 V
        esac

        # 从 `nkvers` 输出中提取 4 位发布年份/批次号(例如 `2403`), 用于拼接 EPKL 仓库路径
        KYLIN_EPKL_RELEASE=${KYLIN_EPKL_RELEASE:-$(printf '%s\n' "$KYLIN_NKVERS_OUTPUT" | sed -nE 's/.*release[[:space:]]+V[0-9]+[[:space:]]+([0-9]{4})\/.*/\1/p' | head -n 1)}
        # 语法说明: `-z "$A" || -z "$B"` 表示两个关键信息任意一个缺失都无法拼接 URL, 报错并提示用户手动设置.
        if [ -z "$KYLIN_VERSION" ] || [ -z "$KYLIN_EPKL_RELEASE" ]; then
            print_error "Cannot detect Kylin release. Set KYLIN_EPKL_URL or KYLIN_EPKL_RELEASE explicitly."
        fi

        # 拼接最终的 Kylin EPKL 仓库 URL, `$(uname -m)` 获取硬件架构(如 `x86_64` 或 `aarch64`)
        KYLIN_EPKL_URL="https://eps-server.openkylin.top/NS/${KYLIN_VERSION}/${KYLIN_EPKL_RELEASE}/EPKL/main/$(uname -m)/"
    fi
    # 语法说明: 使用 `dnf --repofrompath` 动态挂载临时远程仓库 `kylin-epkl`(无需修改 `/etc/yum.repos.d/`),
    # 并通过 `--setopt` 指定本地 GPG 密钥进行包签名校验, 随后用 `--enablerepo=kylin-epkl` 安装依赖.
    dnf --repofrompath="kylin-epkl,$KYLIN_EPKL_URL" \
        --setopt=kylin-epkl.gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-kylin \
        --enablerepo=kylin-epkl install -y $SYSTEM_PACKAGES
    check_success "Failed to install system packages"
    # 同上, 单独尝试安装 `cli11-devel`, 不可用时仅警告不中断
    dnf --repofrompath="kylin-epkl,$KYLIN_EPKL_URL" \
        --setopt=kylin-epkl.gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-kylin \
        --enablerepo=kylin-epkl install -y cli11-devel || echo -e "${YELLOW}cli11-devel is not available; install CLI11 headers manually to build the TENT CLI.${NC}"
else
    print_error "Unsupported OS: $OS"
fi

print_success "System packages installed successfully"

# ==============================================================================
# 8. 初始化并更新 Git 子模块(如 pybind11 等第三方源码依赖)
# ==============================================================================
print_section "Initializing Git Submodules"

# 检查仓库根目录下是否存在 `.gitmodules` 文件
if [ -f "${REPO_ROOT}/.gitmodules" ]; then
    echo "Enter repository root: ${REPO_ROOT}"
    cd "${REPO_ROOT}"
    check_success "Failed to change to repository root directory"

    echo "Initializing git submodules..."
    # `git submodule sync --recursive`: 将 `.gitmodules` 中可能修改过的远程 URL 同步到 `.git/config`
    git submodule sync --recursive
    check_success "Failed to sync git submodules"
    # `git submodule update --init --recursive`: 初始化并递归拉取所有嵌套子模块
    git submodule update --init --recursive
    check_success "Failed to initialize git submodules"

    print_success "Git submodules initialized and updated successfully"
else
    # 如果没有 `.gitmodules`, 说明不是完整的 Git 仓库或目录不对, 返回错误码 1 退出
    echo -e "${YELLOW}No .gitmodules file found. Skipping...${NC}"
    exit 1
fi
# + '[' -f /workspace/.gitmodules ']'
# + cd /workspace
# + git submodule sync --recursive
# + git submodule update --init --recursive

# ==============================================================================
# 9. 验证关键构建工具(getconf 与 ldd)
# ==============================================================================
print_section "Verifying essential build tools"

# 验证 `getconf` 和 `ldd` 是否可用(打包脚本 `build_wheel.sh` 需要用它们探测系统的 glibc 版本以决定 manylinux 标签)
if [ "$OS" = "ubuntu" ] || [ "$OS" = "debian" ]; then
    # 语法说明: `if ! cmd; then` 对命令的退出状态取反, 即"如果命令执行失败(找不到该命令)".
    if ! command -v getconf >/dev/null 2>&1; then
        print_error "getconf not found after installing system packages. This should not happen."
    fi
    if ! command -v ldd >/dev/null 2>&1; then
        print_error "ldd not found after installing system packages. This should not happen."
    fi
    # 语法说明: `2>&1 | head -1` 将标准错误也合并到管道(某些工具会把版本信息打到 stderr), 并仅截取第 1 行输出.
    print_success "getconf found: $(getconf --version 2>&1 | head -1)"
    print_success "ldd found: $(ldd --version 2>&1 | head -1)"
fi
# + '[' ubuntu = ubuntu ']'
# + print_success 'getconf found: getconf (Ubuntu GLIBC 2.35-0ubuntu3.19) 2.35'
# + print_success 'ldd found: ldd (Ubuntu GLIBC 2.35-0ubuntu3.19) 2.35'

# ==============================================================================
# 10. 安装指定版本的 Go 语言环境
# ==============================================================================
print_section "Installing Go $GOVER"

# 标记下载 Go 时是否触发了中国大陆镜像兜底, 用于后续决定是否自动配置 `GOPROXY`
USED_CN_MIRROR=false

# 函数: 下载、解压并安装 Go 到 `/usr/local/go`
install_go() {
    # `uname -m` 返回内核架构名称, 需映射为 Go 官方发布包使用的命名规范(arm64 / amd64)
    ARCH=$(uname -m)
    if [ "$ARCH" = "aarch64" ]; then
        ARCH="arm64"
    elif [ "$ARCH" = "x86_64" ]; then
        ARCH="amd64"
    else
        echo "Unsupported architecture: $ARCH"
        exit 1
    fi
    # ++ uname -m
    # + ARCH=x86_64
    # + ARCH=amd64

    GO_TARBALL="go$GOVER.linux-$ARCH.tar.gz"
    # + GO_TARBALL=go1.26.9.linux-amd64.tar.gz

    # 语法说明: `ARR=(item1 item2 ...)` 是 Bash 索引数组(Indexed Array)定义语法.
    # 业务含义: 按优先级列出多个下载源(官方源 -> Go 中国镜像 -> 阿里云镜像), 实现网络受限环境自动降级.
    GO_DOWNLOAD_URLS=(
        "https://go.dev/dl/${GO_TARBALL}"
        "https://golang.google.cn/dl/${GO_TARBALL}"
        "https://mirrors.aliyun.com/golang/${GO_TARBALL}"
    )

    DOWNLOAD_SUCCESS=false
    # 语法说明: `"${GO_DOWNLOAD_URLS[@]}"` 展开数组中的每一个元素, 加双引号防止元素含空格时被拆散.
    for url in "${GO_DOWNLOAD_URLS[@]}"; do
        echo "Downloading Go $GOVER from ${url}..."
        # `wget` 参数说明:
        #   `-q`: 安静模式, 减少日志刷屏
        #   `--show-progress`: 在 `-q` 模式下仍强制显示下载进度条
        #   `--timeout=30`: 网络超时时间为 30 秒, 防止被墙时卡死太久
        #   `--tries=2`: 最多重试 2 次
        #   `-O "${GO_TARBALL}"`: 指定保存文件名
        if wget -q --show-progress --timeout=30 --tries=2 -O "${GO_TARBALL}" "${url}"; then
            DOWNLOAD_SUCCESS=true
            # 如果成功的 URL 不是官方源, 说明处于受限网络环境, 记录使用过国内镜像
            if [[ "$url" != "https://go.dev/dl/${GO_TARBALL}" ]]; then
                USED_CN_MIRROR=true
            fi
            print_success "Downloaded Go $GOVER from ${url}"
            break # 下载成功即跳出循环, 不再尝试后续镜像
        else
            echo -e "${YELLOW}Failed to download from ${url}, trying next mirror...${NC}"
            # 清理可能残留的半截/损坏压缩包, 避免污染下一次下载
            rm -f "${GO_TARBALL}"
        fi
        # + wget -q --show-progress --timeout=30 --tries=2 -O go1.26.9.linux-amd64.tar.gz https://go.dev/dl/go1.26.9.linux-amd64.tar.gz

    done

    if [ "$DOWNLOAD_SUCCESS" = false ]; then
        print_error "Failed to download Go $GOVER from all mirrors"
    fi

    echo "Installing Go $GOVER..."
    # `tar -C /usr/local -xzf`: `-C` 指定解压目标目录(会在 `/usr/local/go` 下展开), `-x` 解包, `-z` gzip 解压, `-f` 指定文件.
    tar -C /usr/local -xzf "${GO_TARBALL}"
    # + tar -C /usr/local -xzf go1.26.9.linux-amd64.tar.gz

    check_success "Failed to install Go $GOVER"

    # 删除下载的压缩包, 释放磁盘空间
    rm -f "${GO_TARBALL}"
    # + rm -f go1.26.9.linux-amd64.tar.gz

    check_success "Failed to clean up Go installation file"

    print_success "Go $GOVER installed successfully"
}

# 检查系统中是否已有 Go 命令
# 语法说明: `&>/dev/null` 是 Bash 专有简写, 等价于 `>/dev/null 2>&1`.
if command -v go &>/dev/null; then
    # `go version` 输出形如 `go version go1.26.9 linux/amd64`, 用 `awk '{print $3}'` 提取第 3 列即 `go1.26.9`
    GO_VERSION=$(go version | awk '{print $3}')
    if [[ "$GO_VERSION" == "go$GOVER" ]]; then
        echo -e "${YELLOW}Go $GOVER is already installed. Skipping...${NC}"
    else
        echo -e "${YELLOW}Found Go $GO_VERSION. Will install Go $GOVER...${NC}"
        install_go
    fi
else
    install_go
fi
# + command -v go
# + install_go

# 将 Go 可执行目录写入 `~/.bashrc` 的 PATH 中(幂等检查: 避免重复追加)
# 语法说明:
#   - `grep -q "export PATH=\$PATH:/usr/local/go/bin" ~/.bashrc`: 双引号内用 `\$PATH` 转义 `$`, 表示按字面匹配 `$PATH` 而非展开当前 PATH 值.
#   - `!` 取反: 如果 `~/.bashrc` 中尚不存在这行, 才执行追加.
#   - `echo '...' >>~/.bashrc`: 使用单引号 `'...'` 原样输出 `$PATH` 字面量, 并通过 `>>` 追加到文件末尾(注意不是 `>` 覆盖).
if ! grep -q "export PATH=\$PATH:/usr/local/go/bin" ~/.bashrc; then
    echo -e "${YELLOW}Adding Go to your PATH in ~/.bashrc${NC}"
    echo 'export PATH=$PATH:/usr/local/go/bin' >>~/.bashrc
    echo -e "${YELLOW}Please run 'source ~/.bashrc' or start a new terminal to use Go${NC}"
fi
# + grep -q 'export PATH=$PATH:/usr/local/go/bin' /root/.bashrc ~/.bashrc
# + echo 'export PATH=$PATH:/usr/local/go/bin' >>~/.bashrc

# 仅当"下载 Go 时回退到了国内镜像"且"用户尚未自定义 GOPROXY"时, 自动配置国内 Go 模块代理
# 语法说明: `-z "$GOPROXY"` 为真表示 `GOPROXY` 为空或未设置; `-n "$GOPROXY"` 为真表示非空.
if [ "$USED_CN_MIRROR" = true ] && [ -z "$GOPROXY" ]; then
    # `export` 使变量不仅在当前脚本生效, 还会继承给脚本后续启动的所有子进程(如 go build)
    export GOPROXY=https://goproxy.cn,https://goproxy.io,direct
    echo -e "${YELLOW}Detected restricted network (Go was downloaded from a CN mirror).${NC}"
    echo -e "${YELLOW}GOPROXY set to: ${GOPROXY}${NC}"
    # 同样幂等地写入 `~/.bashrc`, 持久化给未来的交互式终端会话
    if ! grep -q "export GOPROXY=" ~/.bashrc; then
        echo 'export GOPROXY=https://goproxy.cn,https://goproxy.io,direct' >>~/.bashrc
        echo -e "${YELLOW}GOPROXY added to ~/.bashrc for future sessions${NC}"
    fi
elif [ -n "$GOPROXY" ]; then
    echo -e "${GREEN}GOPROXY already set to: ${GOPROXY}${NC}"
fi

# ==============================================================================
# 11. 可选安装 SPDK(仅当传入 `--with-spdk` 时执行)
# ==============================================================================
if [ "$INSTALL_SPDK" = true ]; then
    print_section "Installing SPDK"

    if [ "$OS" = "ubuntu" ] || [ "$OS" = "debian" ]; then
        # SPDK 编译依赖 libelf 头文件
        apt-get install -y libelf-dev
        check_success "Failed to install NoF dependencies"
    fi

    cd "${REPO_ROOT}/extern"
    check_success "Failed to change to extern directory"

    # 语法说明: `[ -d "spdk" ]` 判断 `spdk` 是否存在且为目录(`-d` = directory).
    # 业务含义: 若之前存在残留目录, 先彻底清理再克隆, 保证全新干净的编译环境.
    if [ -d "spdk" ]; then
        echo -e "${YELLOW}SPDK directory already exists. Removing for fresh install...${NC}"
        rm -rf spdk
        check_success "Failed to remove existing SPDK directory"
    fi

    # 克隆 SPDK 源码(支持通过前面定义的 `${GITHUB_PROXY}` 走代理)
    echo "Cloning SPDK from ${GITHUB_PROXY}/spdk/spdk.git..."
    git clone ${GITHUB_PROXY}/spdk/spdk.git
    check_success "Failed to clone SPDK"

    cd spdk
    check_success "Failed to change to SPDK directory"

    # 切换到 Mooncake 经过验证的固定版本 tag: `v23.01.1`
    echo "Checking out SPDK version v23.01.1..."
    git checkout v23.01.1
    check_success "Failed to checkout SPDK version v23.01.1"

    # 初始化 SPDK 自身的子模块(例如内置的 DPDK、isa-l 等)
    echo "Initializing SPDK submodules..."
    git submodule update --init
    check_success "Failed to initialize SPDK submodules"

    # 运行 SPDK 官方依赖安装脚本, 并开启 `--rdma` 选项安装 RDMA 相关依赖
    echo "Installing SPDK dependencies..."
    ./scripts/pkgdep.sh --rdma
    check_success "Failed to install SPDK RDMA dependencies"

    # 配置编译选项, 启用 RDMA 传输支持(用于 NVMe-oF over RDMA)
    echo "Configuring SPDK with RDMA support..."
    ./configure --with-rdma
    check_success "Failed to configure SPDK"

    # 语法说明: `$(nproc)` 返回系统可用的 CPU 逻辑核心数, `make -j$(nproc)` 开启全核并行编译以极大缩短耗时.
    echo "Building SPDK (using $(nproc) cores)..."
    make -j$(nproc)
    check_success "Failed to build SPDK"

    # 将编译好的 SPDK 头文件和库安装到系统标准路径(通常为 `/usr/local`)
    echo "Installing SPDK..."
    make install
    check_success "Failed to install SPDK"

    # 语法说明: `ls dpdk/build/lib/*.a` 利用通配符(Glob)检查是否存在 DPDK 静态库文件.
    # 之所以先用 `ls ... >/dev/null 2>&1` 判断, 是因为如果目录下没有 `.a` 文件, 直接执行 `cp` 会报错退出.
    if ls dpdk/build/lib/*.a >/dev/null 2>&1; then
        echo "Copying DPDK libraries to /usr/local/lib..."
        # SPDK 的 `make install` 不会自动复制内置编译的 DPDK 静态库, 需手动拷贝供后续链接使用
        cp dpdk/build/lib/*.a /usr/local/lib/
        check_success "Failed to copy DPDK libraries"
    fi

    print_success "SPDK installed successfully"
    cd "${REPO_ROOT}"
fi

# ==============================================================================
# 12. 收尾: 切回仓库根目录并输出安装摘要
# ==============================================================================
cd "${REPO_ROOT}"

print_section "Installation Complete"
echo -e "${GREEN}All dependencies have been successfully installed!${NC}"
echo -e "The following components were installed:"
echo -e "  ${GREEN}✓${NC} System packages"
echo -e "  ${GREEN}✓${NC} Git submodules"
echo -e "  ${GREEN}✓${NC} Go $GOVER"
if [ "$INSTALL_SPDK" = true ]; then
    echo -e "  ${GREEN}✓${NC} SPDK (v23.01.1)"
fi
echo
echo -e "You can now build and run Mooncake."
# 提示用户: 由于脚本运行在子 Shell 进程中, 脚本内对 `~/.bashrc` 的修改不会自动同步到用户的父 Shell,
# 需要重新打开终端或手动 `source ~/.bashrc` 才能直接找到 `go` 命令.
echo -e "${YELLOW}Note: You may need to restart your terminal or run 'source ~/.bashrc' to use Go.${NC}"

if [ "$INSTALL_SPDK" = true ]; then
    # 提示用户: 使用 SPDK 前还需要在操作系统层面配置大页内存(hugepages)和 RDMA 环境
    echo -e "${YELLOW}Note: SPDK requires hugepages and RDMA configuration. Please refer to SPDK documentation for setup.${NC}"
fi
