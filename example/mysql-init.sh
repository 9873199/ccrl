#!/bin/bash
set -e

# 加载 NACOS_VERSION
source .env
CLEAN_VERSION=${NACOS_VERSION#v}
# deal -slim, -SNAPSHOT etc.
CLEAN_VERSION=${CLEAN_VERSION%-*}

NEW_SCHEMA_PATH="plugin-default-impl/nacos-default-datasource-plugin/nacos-datasource-plugin-mysql/src/main/resources/META-INF/mysql-schema.sql"
OLD_SCHEMA_PATH="distribution/conf/mysql-schema.sql"
BASE_URL="https://raw.githubusercontent.com/alibaba/nacos"

TARGET_DIR="./mysql-init"
VERSIONED_FILE="${TARGET_DIR}/${CLEAN_VERSION}-mysql-schema.sql"
FINAL_FILE="${TARGET_DIR}/mysql-schema.sql"

# 创建目录
mkdir -p "${TARGET_DIR}"

# 下载 schema 文件的候选 URL 列表（新路径优先）
URLS=(
  "${BASE_URL}/${CLEAN_VERSION}/${NEW_SCHEMA_PATH}"
  "${BASE_URL}/${CLEAN_VERSION}/${OLD_SCHEMA_PATH}"
)

# 如果剥离后缀后的版本号与原始版本不同，也将原始版本号加入候选
if [ "${CLEAN_VERSION}" != "${NACOS_VERSION#v}" ]; then
  RAW_VERSION="${NACOS_VERSION#v}"
  URLS+=(
    "${BASE_URL}/${RAW_VERSION}/${NEW_SCHEMA_PATH}"
    "${BASE_URL}/${RAW_VERSION}/${OLD_SCHEMA_PATH}"
  )
fi

echo "⬇️  Downloading MySQL schema for Nacos ${NACOS_VERSION}..."

DOWNLOADED=false
for url in "${URLS[@]}"; do
  if curl -sSL --fail "$url" -o "${VERSIONED_FILE}" 2>/dev/null; then
    DOWNLOADED=true
    break
  else
    echo "⚠️  Not found: $url"
  fi
done

# 校验下载
if [ "${DOWNLOADED}" != "true" ] || [ ! -s "${VERSIONED_FILE}" ]; then
  echo "❌ Failed to download MySQL schema for Nacos ${NACOS_VERSION}"
  echo "   Tried the following URLs:"
  for url in "${URLS[@]}"; do
    echo "     - $url"
  done
  rm -f "${VERSIONED_FILE}"
  exit 1
fi

# 拷贝为标准文件名供 MySQL 初始化使用
cp "${VERSIONED_FILE}" "${FINAL_FILE}"

# 删除原始版本号文件
rm -f "${VERSIONED_FILE}"

echo "✅ Downloaded and prepared: ${FINAL_FILE}"