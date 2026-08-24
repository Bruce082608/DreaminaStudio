"""Apply the Dreamina Studio compatibility patch to jimeng-cli 0.3.9."""

import argparse
import json
from pathlib import Path


MODEL_ID = "jimeng-video-seedance-2.5"
MODEL_KEY = "dreamina_seedance_45_pro"
# Standard (non-VIP) tiers must keep the plain official request keys; the
# "_vision" keys are the VIP/全能参考 tier on the official platform, and
# sending them for standard selections is billed at the VIP credit rate.
PRO_MODEL_KEY = "dreamina_seedance_40_pro"
PRO_VIP_MODEL_KEY = "dreamina_seedance_40_pro_vision"
FAST_MODEL_KEY = "dreamina_seedance_40"
FAST_VIP_MODEL_KEY = "dreamina_seedance_40_vision"
MINI_MODEL_KEY = "dreamina_seedance_40_mini"
MODEL_BENEFIT = "seedance_25_720p_output"
CURRENT_DRAFT_VERSION = "3.3.26"
CURRENT_REQUEST_DA_VERSION = "3.1.3"
VIDEO_ROI_SCENARIO = "image_video_generation"
VIDEO_ROI_FEATURE_ENTRANCE = "to-generate"
VIDEO_ROI_TOOL_ID = "tool_video"
FAST_REFERENCE_BENEFIT = "seedance_20_fast_720p_output"
FAST_VIDEO_BENEFIT = "seedance_20_fast_720p_output"
FAST_VIP_REFERENCE_BENEFIT = "seedance_20_fast_720p_output"
FAST_VIP_VIDEO_BENEFIT = "seedance_20_fast_720p_output"
FAST_VIP_5_SECOND_BENEFIT = "seedance_20_fast_720p_output"
PRO_REFERENCE_BENEFIT = "seedance_20_pro_720p_output"
PRO_VIP_REFERENCE_BENEFIT = "seedance_20_pro_720p_output"
MINI_BENEFIT = "seedance_20_mini_720p_output"
MINI_REFERENCE_BENEFIT = "seedance_20_mini_720p_output"
MINI_8_SECOND_BENEFIT = "seedance_20_mini_720p_output"
VIDEO_MODEL_QUERY_MARKERS = (
    "need_beta_model",
    "need_cache",
    "need_refresh",
    "is_client_filter",
)


def replace_exact(text: str, old: str, new: str, *, expected: int, label: str) -> str:
    count = text.count(old)
    if count != expected:
        raise RuntimeError(f"{label}: expected {expected} match(es), found {count}")
    return text.replace(old, new)


def patch_chunk(text: str, *, module_format: str) -> str:
    read_json = "fs.readJson" if module_format == "ESM" else "import_fs_extra.default.readJson"
    browser_cookie_resolver = '''async function resolveBrowserCookies(refreshToken) {
  const { token } = parseProxyFromToken(refreshToken);
  if (COOKIE_EXTRAS_BY_TOKEN.has(token)) return;
  let pending = COOKIE_EXTRAS_REQUEST_BY_TOKEN.get(token);
  if (!pending) {
    pending = (async () => {
      const cookieFile = process.env.JIMENG_BROWSER_COOKIES_FILE;
      if (!cookieFile) {
        COOKIE_EXTRAS_BY_TOKEN.set(token, {});
        return;
      }
      try {
        const payload = await __READ_JSON__(cookieFile);
        const cookies = payload && typeof payload.cookies === "object" ? payload.cookies : {};
        const selected = {};
        for (const name of BROWSER_COOKIE_NAMES) {
          const value = cookies[name];
          if (typeof value === "string" && value && !/[;\\r\\n]/.test(value)) {
            selected[name] = value;
          }
        }
        COOKIE_EXTRAS_BY_TOKEN.set(token, selected);
      } catch {
        COOKIE_EXTRAS_BY_TOKEN.set(token, {});
      }
    })();
    COOKIE_EXTRAS_REQUEST_BY_TOKEN.set(token, pending);
  }
  try {
    await pending;
  } finally {
    COOKIE_EXTRAS_REQUEST_BY_TOKEN.delete(token);
  }
}
'''.replace("__READ_JSON__", read_json)
    text = replace_exact(
        text,
        "function getVideoBenefitType(model) {",
        "function getVideoBenefitType(model, duration = 0) {",
        expected=1,
        label=f"{module_format} duration-aware video benefit mapping",
    )
    text = replace_exact(
        text,
        '''  if (model.includes("40_pro")) {
    return "dreamina_video_seedance_20_pro";
  }
  if (model.includes("40")) {
    return "dreamina_video_seedance_20_fast";
  }''',
        f'''  if (model.includes("45_pro")) {{
    return "{MODEL_BENEFIT}";
  }}
  if (model.includes("40_mini")) {{
    if (duration <= 5) return "{MINI_REFERENCE_BENEFIT}";
    if (duration <= 8) return "{MINI_8_SECOND_BENEFIT}";
    return "{MINI_BENEFIT}";
  }}
  if (model.includes("40_pro_vision")) {{
    return "{PRO_VIP_REFERENCE_BENEFIT}";
  }}
  if (model.includes("40_pro")) {{
    return "{PRO_REFERENCE_BENEFIT}";
  }}
  if (model.includes("40_vision")) {{
    return duration <= 5 ? "{FAST_VIP_5_SECOND_BENEFIT}" : "{FAST_VIP_VIDEO_BENEFIT}";
  }}
  if (model.includes("40")) {{
    return "{FAST_VIDEO_BENEFIT}";
  }}''',
        expected=1,
        label=f"{module_format} standard video benefit mapping",
    )
    text = replace_exact(
        text,
        '''function generateCookie(refreshToken) {
  const { token: tokenWithRegion } = parseProxyFromToken(refreshToken);
  assertTokenWithoutRegionPrefix(tokenWithRegion);
  const token = tokenWithRegion;
  const sidGuardTtl = 5184e3;
  const sidGuardIssuedAt = util_default.unixTimestamp();
  const sidGuardExpireAt = encodeURIComponent(
    new Date((sidGuardIssuedAt + sidGuardTtl) * 1e3).toUTCString()
  ).replace(/%20/g, "+");
  return [
    `_tea_web_id=${WEB_ID}`,
    `is_staff_user=false`,
    `sid_guard=${token}%7C${sidGuardIssuedAt}%7C${sidGuardTtl}%7C${sidGuardExpireAt}`,
    `uid_tt=${USER_ID}`,
    `uid_tt_ss=${USER_ID}`,
    `sid_tt=${token}`,
    `sessionid=${token}`,
    `sessionid_ss=${token}`
  ].join("; ");
}''',
        '''var BROWSER_COOKIE_NAMES = /* @__PURE__ */ new Set([
  "_tea_web_id",
  "fpk1",
  "passport_csrf_token",
  "passport_csrf_token_default",
  "s_v_web_id",
  "ttwid",
  "uifid",
  "uifid_temp",
  "x-web-secsdk-uid"
]);
var COOKIE_EXTRAS_BY_TOKEN = /* @__PURE__ */ new Map();
var COOKIE_EXTRAS_REQUEST_BY_TOKEN = /* @__PURE__ */ new Map();
var COOKIE_USER_ID_BY_TOKEN = /* @__PURE__ */ new Map();
var COOKIE_USER_ID_REQUEST_BY_TOKEN = /* @__PURE__ */ new Map();
function getCookieWebId(refreshToken) {
  const { token } = parseProxyFromToken(refreshToken);
  const browserCookies = COOKIE_EXTRAS_BY_TOKEN.get(token) || {};
  return browserCookies._tea_web_id || WEB_ID;
}
function generateCookie(refreshToken) {
  const { token: tokenWithRegion } = parseProxyFromToken(refreshToken);
  assertTokenWithoutRegionPrefix(tokenWithRegion);
  const token = tokenWithRegion;
  const cookieUserId = COOKIE_USER_ID_BY_TOKEN.get(token) || USER_ID;
  const browserCookies = COOKIE_EXTRAS_BY_TOKEN.get(token) || {};
  const sidGuardTtl = 5184e3;
  const sidGuardIssuedAt = util_default.unixTimestamp();
  const sidGuardExpireAt = encodeURIComponent(
    new Date((sidGuardIssuedAt + sidGuardTtl) * 1e3).toUTCString()
  ).replace(/%20/g, "+");
  const cookieParts = [
    `_tea_web_id=${getCookieWebId(token)}`,
    `is_staff_user=false`,
    `sid_guard=${token}%7C${sidGuardIssuedAt}%7C${sidGuardTtl}%7C${sidGuardExpireAt}`,
    `uid_tt=${cookieUserId}`,
    `uid_tt_ss=${cookieUserId}`,
    `sid_tt=${token}`,
    `sessionid=${token}`,
    `sessionid_ss=${token}`
  ];
  for (const [name, value] of Object.entries(browserCookies)) {
    if (name !== "_tea_web_id") cookieParts.push(`${name}=${value}`);
  }
  return cookieParts.join("; ");
}
async function resolveCookieUserId(refreshToken, regionInfo) {
  if (regionInfo.isInternational) return;
  const { token } = parseProxyFromToken(refreshToken);
  if (COOKIE_USER_ID_BY_TOKEN.has(token)) return;
  let pending = COOKIE_USER_ID_REQUEST_BY_TOKEN.get(token);
  if (!pending) {
    pending = (async () => {
      try {
        const accountInfo = await request(
          "POST",
          "/passport/account/info/v2",
          token,
          regionInfo,
          { params: { account_sdk_source: "web" } }
        );
        const nested = accountInfo && typeof accountInfo.data === "object" ? accountInfo.data : null;
        const userId = accountInfo && (accountInfo.user_id || (nested == null ? void 0 : nested.user_id));
        if (typeof userId === "string" || typeof userId === "number") {
          COOKIE_USER_ID_BY_TOKEN.set(token, String(userId));
        }
      } catch {
        // Keep the generated fallback ID when account metadata is temporarily unavailable.
      }
    })();
    COOKIE_USER_ID_REQUEST_BY_TOKEN.set(token, pending);
  }
  try {
    await pending;
  } finally {
    COOKIE_USER_ID_REQUEST_BY_TOKEN.delete(token);
  }
}''',
        expected=1,
        label=f"{module_format} generation cookie anchor",
    )
    text = replace_exact(
        text,
        "async function resolveCookieUserId(refreshToken, regionInfo) {",
        browser_cookie_resolver + "async function resolveCookieUserId(refreshToken, regionInfo) {",
        expected=1,
        label=f"{module_format} browser cookie loader",
    )
    text = replace_exact(
        text,
        '''  await acquireToken(tokenWithRegion);
  const deviceTime = util_default.unixTimestamp();''',
        '''  await acquireToken(tokenWithRegion);
  await resolveBrowserCookies(tokenWithRegion);
  if (uri !== "/passport/account/info/v2") {
    await resolveCookieUserId(tokenWithRegion, regionInfo);
  }
  const deviceTime = util_default.unixTimestamp();''',
        expected=1,
        label=f"{module_format} authenticated cookie user identity",
    )
    text = replace_exact(
        text,
        '...isUS || isHK || isJP || isSG ? {} : { webId: WEB_ID },',
        '...isUS || isHK || isJP || isSG ? {} : { webId: getCookieWebId(tokenWithRegion) },',
        expected=1,
        label=f"{module_format} browser web identity",
    )
    text = replace_exact(
        text,
        'var DRAFT_VERSION_OMNI = "3.3.12";',
        f'var DRAFT_VERSION_OMNI = "{CURRENT_DRAFT_VERSION}";',
        expected=1,
        label=f"{module_format} current omni draft version",
    )
    text = replace_exact(
        text,
        "        return hqVideoUrl;",
        "        return { videoUrl: hqVideoUrl, taskId: historyId };",
        expected=1,
        label=f"{module_format} completed high-quality video task identity",
    )
    text = replace_exact(
        text,
        "  return fallbackVideoUrl;",
        "  return { videoUrl: fallbackVideoUrl, taskId: historyId };",
        expected=1,
        label=f"{module_format} completed fallback video task identity",
    )
    text = replace_exact(
        text,
        'var VIDEO_MODEL_MAP = {\n  "jimeng-video-seedance-2.0": "dreamina_seedance_40_pro",',
        f'var VIDEO_MODEL_MAP = {{\n  "jimeng-video-seedance-2.5": "dreamina_seedance_45_pro",\n  "jimeng-video-seedance-2.0-mini": "dreamina_seedance_40_mini",\n  "jimeng-video-seedance-2.0": "{PRO_MODEL_KEY}",',
        expected=1,
        label=f"{module_format} Seedance 2.5 model map",
    )
    text = replace_exact(
        text,
        '  "jimeng-video-seedance-2.0-fast": "dreamina_seedance_40",\n'
        '  "jimeng-video-seedance-2.0-vip": "dreamina_seedance_40_pro_vip",',
        f'  "jimeng-video-seedance-2.0-fast": "{FAST_MODEL_KEY}",\n'
        '  "jimeng-video-seedance-2.0-vip": "dreamina_seedance_40_pro_vip",',
        expected=1,
        label=f"{module_format} Seedance 2.0 Fast request key",
    )
    text = replace_exact(
        text,
        '  "jimeng-video-seedance-2.0-vip": "dreamina_seedance_40_pro_vip",',
        f'  "jimeng-video-seedance-2.0-vip": "{PRO_VIP_MODEL_KEY}",',
        expected=1,
        label=f"{module_format} Seedance 2.0 VIP request key",
    )
    text = replace_exact(
        text,
        '  "jimeng-video-seedance-2.0-fast-vip": "dreamina_seedance_40_vip",',
        f'  "jimeng-video-seedance-2.0-fast-vip": "{FAST_VIP_MODEL_KEY}",',
        expected=1,
        label=f"{module_format} Seedance 2.0 Fast VIP request key",
    )
    text = replace_exact(
        text,
        '  const is35Pro = model.includes("3.5_pro");\n  const is40Pro = model.includes("40_pro");\n  const is40 = model.includes("40") && !model.includes("40_pro");',
        '  const is35Pro = model.includes("3.5_pro");\n'
        '  const is45Pro = model.includes("45_pro");\n'
        '  const is40ProVision = model.includes("40_pro_vision");\n'
        '  const is40Pro = model.includes("40_pro") && !is40ProVision;\n'
        '  const is40Mini = model.includes("40_mini");\n'
        '  const is40Vision = model.includes("40_vision");\n'
        '  const is40 = model === "dreamina_seedance_40";',
        expected=1,
        label=f"{module_format} current Seedance model detection",
    )
    text = replace_exact(
        text,
        '  } else if (is40Pro || is40) {',
        '  } else if (is45Pro || is40ProVision || is40Pro || is40Mini || is40Vision || is40) {',
        expected=1,
        label=f"{module_format} current Seedance duration",
    )
    text = replace_exact(
        text,
        '  if (isOmniMode && !is40Pro && !is40) {',
        '  if (isOmniMode && !is45Pro && !is40ProVision && !is40Pro && !is40Mini && !is40Vision && !is40) {',
        expected=1,
        label=f"{module_format} current Seedance reference support",
    )
    text = replace_exact(
        text,
        '    const omniBenefitType = is40 ? OMNI_BENEFIT_TYPE_FAST : OMNI_BENEFIT_TYPE;',
        '    const omniBenefitType = is45Pro\n'
        f'      ? "{MODEL_BENEFIT}"\n'
        f'      : is40ProVision ? "{PRO_VIP_REFERENCE_BENEFIT}"\n'
        f'      : is40Pro ? "{PRO_REFERENCE_BENEFIT}"\n'
        f'      : is40Mini ? (actualDuration <= 5 ? "{MINI_REFERENCE_BENEFIT}" : actualDuration <= 8 ? "{MINI_8_SECOND_BENEFIT}" : "{MINI_BENEFIT}")\n'
        f'      : is40Vision ? (actualDuration <= 5 ? "{FAST_VIP_5_SECOND_BENEFIT}" : "{FAST_VIP_REFERENCE_BENEFIT}")\n'
        f'      : is40 ? "{FAST_REFERENCE_BENEFIT}" : OMNI_BENEFIT_TYPE;',
        expected=1,
        label=f"{module_format} current reference benefits",
    )
    text = replace_exact(
        text,
        "getVideoBenefitType(model)",
        "getVideoBenefitType(model, actualDuration)",
        expected=2,
        label=f"{module_format} duration-aware standard benefit calls",
    )
    text = replace_exact(
        text,
        '        da_version: DRAFT_VERSION_OMNI\n      },',
        f'        da_version: "{CURRENT_REQUEST_DA_VERSION}",\n'
        '        commerce_with_input_video: "1"\n'
        '      },',
        expected=1,
        label=f"{module_format} current reference request parameters",
    )
    text = replace_exact(
        text,
        '  const videoReferer = getRefererByRegion(regionInfo, "/ai-tool/generate?type=video", "/ai-tool/generate?type=video");',
        f'''  const roiFeatureKey = isOmniMode ||
    requestData.data.draft_content.includes('"material_type":"image"') ||
    requestData.data.draft_content.includes('"first_frame_image":{{') ||
    requestData.data.draft_content.includes('"end_frame_image":{{')
    ? "image_to_video"
    : "text_to_video";
  const roiGenerateType = roiFeatureKey === "image_to_video" ? "i2v" : "t2v";
  requestData.params = {{
    ...requestData.params,
    generate_id: `gen-${{util_default.uuid()}}`,
    // Axios performs the single URL-encoding pass used by the current web client.
    babi_param: JSON.stringify({{
      feature_entrance: "{VIDEO_ROI_FEATURE_ENTRANCE}",
      feature_entrance_detail: `{VIDEO_ROI_FEATURE_ENTRANCE}-${{roiFeatureKey}}`,
      feature_key: roiFeatureKey,
      scenario: "{VIDEO_ROI_SCENARIO}",
      edit_type: "tool",
      tool_id: "{VIDEO_ROI_TOOL_ID}",
      sub_tool_id: "{VIDEO_ROI_TOOL_ID}",
      tab_name: "tool",
      enter_from: "tool",
      template_id: "",
      scene_lv1: "tool",
      scene_lv2: "{VIDEO_ROI_TOOL_ID}",
      extra_param: {{
        model_id: model,
        generate_type: roiGenerateType
      }}
    }})
  }};
  const videoReferer = getRefererByRegion(regionInfo, "/ai-tool/generate?type=video", "/ai-tool/generate?type=video");''',
        expected=1,
        label=f"{module_format} current video ROI query parameters",
    )
    text = replace_exact(
        text,
        '      if (model.includes("seedance_40")) capabilityTags.add("omni_reference");',
        '      if (model.includes("seedance-2.5") || model.includes("seedance-2.0")) capabilityTags.add("omni_reference");',
        expected=1,
        label=f"{module_format} dynamic reference capability",
    )
    text = replace_exact(
        text,
        "async function getLiveModels(authorization, xRegion, options = {}) {",
        '''function expandCurrentSeedanceAliases(modelIds) {
  const expanded = new Set(modelIds);
  const aliasPairs = [
    ["jimeng-video-seedance-2.0", "jimeng-video-seedance-2.0-vip"],
    ["jimeng-video-seedance-2.0-fast", "jimeng-video-seedance-2.0-fast-vip"]
  ];
  for (const [standardId, vipId] of aliasPairs) {
    if (expanded.has(standardId) || expanded.has(vipId)) {
      expanded.add(standardId);
      expanded.add(vipId);
    }
  }
  return Array.from(expanded);
}
async function getLiveModels(authorization, xRegion, options = {}) {''',
        expected=1,
        label=f"{module_format} current Seedance capability aliases",
    )
    text = replace_exact(
        text,
        "    const modelIds = Array.from(new Set(mapped)).sort();",
        "    const modelIds = expandCurrentSeedanceAliases(mapped).sort();",
        expected=1,
        label=f"{module_format} discovered Seedance aliases",
    )
    text = replace_exact(
        text,
        "    const videoIds = videoModels.map((m) => reverseMap[m.reqKey]).filter(Boolean);",
        "    const videoIds = expandCurrentSeedanceAliases(videoModels.map((m) => reverseMap[m.reqKey]).filter(Boolean));",
        expected=1,
        label=f"{module_format} token Seedance capability aliases",
    )
    text = replace_exact(
        text,
        '    request("post", "/mweb/v1/video_generate/get_common_config", token, regionInfo, {\n'
        '      data: { scene: "generate_video", params: {} }\n'
        '    })',
        '    request("post", "/mweb/v1/video_generate/get_common_config", token, regionInfo, {\n'
        '      data: { scene: "generate_video", params: {} },\n'
        '      params: {\n'
        '        need_beta_model: true,\n'
        '        need_cache: true,\n'
        '        need_refresh: false,\n'
        '        is_client_filter: true,\n'
        '        scene: "generate_video",\n'
        '        web_version: "7.5.0"\n'
        '      }\n'
        '    })',
        expected=1,
        label=f"{module_format} beta video model query",
    )
    return text


def patch_cli(text: str, *, module_format: str) -> str:
    old_models = (
        'var VIDEO_OMNI_SUPPORTED_MODELS = /* @__PURE__ */ '
        'new Set(["jimeng-video-seedance-2.0", "jimeng-video-seedance-2.0-fast"]);'
    )
    new_models = (
        'var VIDEO_OMNI_SUPPORTED_MODELS = /* @__PURE__ */ '
        'new Set(["jimeng-video-seedance-2.5", "jimeng-video-seedance-2.0", '
        '"jimeng-video-seedance-2.0-vip", "jimeng-video-seedance-2.0-fast", '
        '"jimeng-video-seedance-2.0-fast-vip", "jimeng-video-seedance-2.0-mini"]);'
    )
    text = replace_exact(
        text,
        old_models,
        new_models,
        expected=1,
        label=f"{module_format} CLI reference validation",
    )
    text = replace_exact(
        text,
        '''    if (typeof result !== "string") {
      if (isJson) deps.printCommandJson("video.generate", result, { wait, mode: cliMode });
      else deps.printTaskInfo(result);
      return;
    }
    const videoUrl = result;''',
        '''    const completedVideo = result && typeof result === "object" && typeof result.videoUrl === "string" ? result : null;
    if (typeof result !== "string" && !completedVideo) {
      if (isJson) deps.printCommandJson("video.generate", result, { wait, mode: cliMode });
      else deps.printTaskInfo(result);
      return;
    }
    const videoUrl = completedVideo ? completedVideo.videoUrl : result;''',
        expected=1,
        label=f"{module_format} completed video result metadata",
    )
    text = replace_exact(
        text,
        '''        { data: [{ url: videoUrl }], files: [filePath] },
        { wait, mode: cliMode }''',
        '''        {
          data: [{ url: videoUrl }],
          files: [filePath],
          ...completedVideo && completedVideo.taskId ? { task_id: completedVideo.taskId } : {}
        },
        { wait, mode: cliMode }''',
        expected=1,
        label=f"{module_format} completed video task id output",
    )
    return replace_exact(
        text,
        "omni_reference mode requires --model jimeng-video-seedance-2.0 or jimeng-video-seedance-2.0-fast",
        "omni_reference mode requires a current Seedance 2.0 or Seedance 2.5 model",
        expected=1,
        label=f"{module_format} CLI reference validation message",
    )


def patch_file(path: Path, transform, *, module_format: str) -> None:
    original = path.read_text(encoding="utf-8")
    patched = transform(original, module_format=module_format)
    path.write_text(patched, encoding="utf-8")


def verify(package_root: Path) -> None:
    package = json.loads((package_root / "package.json").read_text(encoding="utf-8"))
    if package.get("name") != "jimeng-cli" or package.get("version") != "0.3.9":
        raise RuntimeError("Seedance 2.5 patch only supports jimeng-cli@0.3.9")

    chunk = (package_root / "dist" / "chunk-YGPPXQGV.js").read_text(encoding="utf-8")
    cli = (package_root / "dist" / "cli" / "index.js").read_text(encoding="utf-8")
    for value in (
        MODEL_ID,
        MODEL_KEY,
        PRO_MODEL_KEY,
        PRO_VIP_MODEL_KEY,
        FAST_MODEL_KEY,
        FAST_VIP_MODEL_KEY,
        MINI_MODEL_KEY,
        MODEL_BENEFIT,
        CURRENT_DRAFT_VERSION,
        CURRENT_REQUEST_DA_VERSION,
        VIDEO_ROI_SCENARIO,
        VIDEO_ROI_FEATURE_ENTRANCE,
        VIDEO_ROI_TOOL_ID,
        FAST_REFERENCE_BENEFIT,
        FAST_VIDEO_BENEFIT,
        FAST_VIP_REFERENCE_BENEFIT,
        FAST_VIP_VIDEO_BENEFIT,
        FAST_VIP_5_SECOND_BENEFIT,
        PRO_REFERENCE_BENEFIT,
        PRO_VIP_REFERENCE_BENEFIT,
        MINI_BENEFIT,
        MINI_REFERENCE_BENEFIT,
        MINI_8_SECOND_BENEFIT,
        "commerce_with_input_video",
        "BROWSER_COOKIE_NAMES",
        "COOKIE_EXTRAS_BY_TOKEN",
        "resolveBrowserCookies",
        "getCookieWebId",
        "JIMENG_BROWSER_COOKIES_FILE",
        "expandCurrentSeedanceAliases",
        "taskId: historyId",
        "COOKIE_USER_ID_BY_TOKEN",
        "resolveCookieUserId",
        'uri !== "/passport/account/info/v2"',
        *VIDEO_MODEL_QUERY_MARKERS,
    ):
        if value not in chunk:
            raise RuntimeError(f"ESM CLI patch verification failed: missing {value}")
    if MODEL_ID not in cli:
        raise RuntimeError(f"ESM CLI patch verification failed: missing {MODEL_ID}")
    for model_id in (
        MODEL_ID,
        "jimeng-video-seedance-2.0",
        "jimeng-video-seedance-2.0-vip",
        "jimeng-video-seedance-2.0-fast",
        "jimeng-video-seedance-2.0-fast-vip",
        "jimeng-video-seedance-2.0-mini",
    ):
        if model_id not in cli:
            raise RuntimeError(f"ESM CLI patch verification failed: missing {model_id}")

    cjs_cli = (package_root / "dist" / "cli" / "index.cjs").read_text(encoding="utf-8")
    for value in (
        MODEL_ID,
        MODEL_KEY,
        PRO_MODEL_KEY,
        PRO_VIP_MODEL_KEY,
        FAST_MODEL_KEY,
        FAST_VIP_MODEL_KEY,
        MINI_MODEL_KEY,
        MODEL_BENEFIT,
        CURRENT_DRAFT_VERSION,
        CURRENT_REQUEST_DA_VERSION,
        VIDEO_ROI_SCENARIO,
        VIDEO_ROI_FEATURE_ENTRANCE,
        VIDEO_ROI_TOOL_ID,
        FAST_REFERENCE_BENEFIT,
        FAST_VIDEO_BENEFIT,
        FAST_VIP_REFERENCE_BENEFIT,
        FAST_VIP_VIDEO_BENEFIT,
        FAST_VIP_5_SECOND_BENEFIT,
        PRO_REFERENCE_BENEFIT,
        PRO_VIP_REFERENCE_BENEFIT,
        MINI_BENEFIT,
        MINI_REFERENCE_BENEFIT,
        MINI_8_SECOND_BENEFIT,
        "commerce_with_input_video",
        "BROWSER_COOKIE_NAMES",
        "COOKIE_EXTRAS_BY_TOKEN",
        "resolveBrowserCookies",
        "getCookieWebId",
        "JIMENG_BROWSER_COOKIES_FILE",
        "expandCurrentSeedanceAliases",
        "task_id: completedVideo.taskId",
        "COOKIE_USER_ID_BY_TOKEN",
        "resolveCookieUserId",
        'uri !== "/passport/account/info/v2"',
        *VIDEO_MODEL_QUERY_MARKERS,
    ):
        if value not in cjs_cli:
            raise RuntimeError(f"CommonJS CLI patch verification failed: missing {value}")
    for stale_key in ("dreamina_seedance_40_pro_vip", "dreamina_seedance_40_vip"):
        if stale_key in chunk or stale_key in cjs_cli:
            raise RuntimeError(f"CLI patch verification failed: stale model key {stale_key}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("package_root", type=Path)
    args = parser.parse_args()
    root = args.package_root.resolve()

    package = json.loads((root / "package.json").read_text(encoding="utf-8"))
    if package.get("name") != "jimeng-cli" or package.get("version") != "0.3.9":
        raise RuntimeError("Seedance 2.5 patch only supports jimeng-cli@0.3.9")

    patch_file(root / "dist" / "chunk-YGPPXQGV.js", patch_chunk, module_format="ESM")
    patch_file(root / "dist" / "cli" / "index.js", patch_cli, module_format="ESM")
    cjs_cli = root / "dist" / "cli" / "index.cjs"
    patch_file(cjs_cli, patch_chunk, module_format="CommonJS")
    patch_file(cjs_cli, patch_cli, module_format="CommonJS")
    verify(root)


if __name__ == "__main__":
    main()
