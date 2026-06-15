#!/bin/bash
set -e

# 加载 NACOS_VERSION
source .env

# 规范化版本号：
#  1) 去掉可能混入的空白/回车（如 .env 是 CRLF 行尾）
#  2) 剥离前缀 v（Nacos 的 GitHub tag 不带 v，例如 3.2.2）
#  3) 剥离 -slim 等镜像专用后缀，得到纯版本号
CLEAN_VERSION=${NACOS_VERSION//[$'\t\r\n ']/}
CLEAN_VERSION=${CLEAN_VERSION#v}
CLEAN_VERSION=${CLEAN_VERSION%-slim}
CLEAN_VERSION=${CLEAN_VERSION%-*}

NEW_SCHEMA_URL="https://raw.githubusercontent.com/alibaba/nacos/${CLEAN_VERSION}/plugin-default-impl/nacos-default-datasource-plugin/nacos-datasource-plugin-mysql/src/main/resources/META-INF/mysql-schema.sql"
OLD_SCHEMA_URL="https://raw.githubusercontent.com/alibaba/nacos/${CLEAN_VERSION}/distribution/conf/mysql-schema.sql"

TARGET_DIR="./mysql-init"
VERSIONED_FILE="${TARGET_DIR}/${CLEAN_VERSION}-mysql-schema.sql"
FINAL_FILE="${TARGET_DIR}/mysql-schema.sql"

# 创建目录
mkdir -p "${TARGET_DIR}"

# 下载 schema 文件（新路径优先，fallback 到老路径）
echo "⬇️  Downloading MySQL schema for Nacos ${CLEAN_VERSION}..."
src_url=""
http_new=$(curl -sL -o "${VERSIONED_FILE}" -w '%{http_code}' "$NEW_SCHEMA_URL" || echo "000")
if [ "$http_new" = "200" ]; then
  src_url="$NEW_SCHEMA_URL"
else
  echo "⚠️  New path returned HTTP ${http_new}, trying legacy path..."
  http_old=$(curl -sL -o "${VERSIONED_FILE}" -w '%{http_code}' "$OLD_SCHEMA_URL" || echo "000")
  if [ "$http_old" = "200" ]; then
    src_url="$OLD_SCHEMA_URL"
  fi
fi

# 校验下载：必须有一次 200 且文件非空（避免把 404 页面体当成 schema）
if [ -z "$src_url" ] || [ ! -s "${VERSIONED_FILE}" ]; then
  echo "❌ Failed to download MySQL schema for Nacos '${CLEAN_VERSION}' (NACOS_VERSION='${NACOS_VERSION}')."
  echo "   Tried these URLs:"
  echo "     - ${NEW_SCHEMA_URL} (HTTP ${http_new:-n/a})"
  echo "     - ${OLD_SCHEMA_URL} (HTTP ${http_old:-n/a})"
  rm -f "${VERSIONED_FILE}"
  exit 1
fi

# 拷贝为标准文件名供 MySQL 初始化使用
cp "${VERSIONED_FILE}" "${FINAL_FILE}"

# 删除原始版本号文件
rm -f "${VERSIONED_FILE}"

echo "✅ Downloaded and prepared: ${FINAL_FILE}"