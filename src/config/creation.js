export const singleClipDurationOptions = Array.from({ length: 11 }, (_, index) => index + 5);

export const ratioOptions = ['16:9', '9:16', '1:1'];

export const jimengModelOptions = [
  {
    value: 'seedance2.0fast',
    label: 'Seedance 2.0 Fast',
    shortLabel: 'Seedance 2.0 Fast',
    pricePer5: 10,
    priceLabel: '10积分 / 5秒',
    speed: '更快',
    quality: '标准',
    cost: '10积分 / 5秒',
  },
  {
    value: 'seedance2.0',
    label: 'Seedance 2.0',
    shortLabel: 'Seedance 2.0',
    pricePer5: 15,
    priceLabel: '15积分 / 5秒',
    speed: '均衡',
    quality: '高',
    cost: '15积分 / 5秒',
  },
  {
    value: 'seedance2.0_vip',
    label: 'Seedance 2.0 VIP',
    shortLabel: 'Seedance 2.0 VIP',
    pricePer5: 70,
    priceLabel: '70积分 / 5秒',
    speed: '较慢',
    quality: '最高',
    cost: '70积分 / 5秒',
  },
  {
    value: 'seedance2.0fast_vip',
    label: 'Seedance 2.0 Fast VIP',
    shortLabel: 'Seedance 2.0 Fast VIP',
    pricePer5: 45,
    priceLabel: '45积分 / 5秒',
    speed: '快',
    quality: '高',
    cost: '45积分 / 5秒',
  },
  {
    value: 'seedance2.5',
    label: 'Seedance 2.5',
    shortLabel: 'Seedance 2.5',
    pricePer5: 130,
    priceLabel: '130积分 / 5秒',
    speed: '旗舰',
    quality: '最高',
    cost: '130积分 / 5秒',
  },
  {
    value: 'seedance2.0mini',
    label: 'Seedance 2.0 Mini',
    shortLabel: 'Seedance 2.0 Mini',
    pricePer5: 30,
    priceLabel: '30积分 / 5秒',
    speed: '最快',
    quality: '轻量',
    cost: '30积分 / 5秒',
  },
];

export const jimengCliDocs = {
  tool: 'dreamina',
  tagline: '即梦官方 AIGC CLI 工具，覆盖登录、账号与生成工作流',
  source: '内容整理自官方 dreamina CLI 内置帮助（build 54f1bdf，2026-06-18）',
  quickStart: [
    '先运行 dreamina login 完成 OAuth 设备登录。',
    '无界面环境运行 dreamina login --headless，再执行 dreamina login checklogin --device_code=<device_code> 完成登录。',
    '运行生成命令，例如 dreamina text2image --prompt="a cat portrait"。',
    '异步任务用 dreamina query_result --submit_id=<id> 查询；用 dreamina list_task 查看已保存任务。',
    '用 dreamina user_credit 查询当前账号剩余积分。',
  ],
  tips: [
    '任意子命令后加 -h 可查看该命令的详细帮助。',
    '登录采用 OAuth Device Flow，终端会输出 verification_uri、user_code 与 device_code。',
    '所有生成操作都会消耗积分。',
    'Seedance 2.0 系列是旗舰视频生成模型家族，追求输出质量时是优选。',
    '全局参数 --version 可输出构建版本信息。',
  ],
  sections: [
    {
      title: '登录与账号',
      commands: [
        {
          name: 'login',
          summary:
            '本地 OAuth 登录态仍有效时直接复用，否则发起 OAuth Device Flow。默认输出 verification_uri、user_code、device_code 并等待授权完成；加 --headless 时仅输出授权信息并退出，不再轮询 checklogin。旧版浏览器回调与手动导入登录方式已停用。',
          flags: [
            { flag: '--headless', help: '输出 OAuth 授权信息后直接退出，不轮询 checklogin' },
          ],
          examples: [
            'dreamina login',
            'dreamina login --headless',
            'dreamina login checklogin --device_code=<device_code> --poll=30',
          ],
        },
        {
          name: 'login checklogin',
          summary:
            '检查上一次 headless OAuth Device Flow 登录的授权结果。传入 dreamina login --headless 或 dreamina relogin --headless 输出的 device_code；--poll=N 最多等待 N 秒，--poll=0 只检查一次。',
          flags: [
            { flag: '--device_code string', help: '上一次 headless OAuth 登录输出的 device code' },
            { flag: '--poll int', help: '超时前最多等待的秒数；0 表示只检查一次' },
          ],
          examples: [
            'dreamina login checklogin --device_code=<device_code>',
            'dreamina login checklogin --device_code=<device_code> --poll=30',
          ],
        },
        {
          name: 'relogin',
          summary:
            '先清除本地 OAuth 登录态，再强制重新走一次 OAuth Device Flow 登录。默认输出授权信息并等待授权完成；--headless 语义与 login 相同。',
          flags: [
            { flag: '--headless', help: '输出 OAuth 授权信息后直接退出，不轮询 checklogin' },
          ],
          examples: ['dreamina relogin', 'dreamina relogin --headless'],
        },
        {
          name: 'logout',
          summary: '移除本地 OAuth 登录态，不影响已保存任务与配置。',
          flags: [],
          examples: ['dreamina logout'],
        },
        {
          name: 'user_credit',
          summary: '查询当前登录用户的剩余 Dreamina 积分。',
          flags: [],
          examples: ['dreamina user_credit'],
        },
      ],
    },
    {
      title: '任务查询',
      commands: [
        {
          name: 'list_task',
          summary: '列出当前登录用户已保存的任务（含状态与结果摘要）。',
          flags: [
            { flag: '--gen_status string', help: '按 gen_status 过滤' },
            { flag: '--gen_task_type string', help: '按 gen_task_type 过滤' },
            { flag: '--limit int', help: '最多返回的任务数（默认 20）' },
            { flag: '--offset int', help: '分页偏移量' },
            { flag: '--submit_id string', help: '按 submit_id 过滤' },
          ],
          examples: ['dreamina list_task', 'dreamina list_task --gen_status=success'],
        },
        {
          name: 'query_result',
          summary: '按 submit_id 查询单个异步任务的当前结果。',
          flags: [
            { flag: '--download_dir string', help: '将结果媒体下载到指定目录' },
            { flag: '--submit_id string', help: '任务的 submit_id' },
          ],
          examples: ['dreamina query_result --submit_id=3f6eb41f425d23a3'],
        },
      ],
    },
    {
      title: '视频生成',
      commands: [
        {
          name: 'text2video',
          summary:
            '提交即梦文生视频任务。任务异步执行，--poll 可先短暂等待，超时后自动退回 query_result 查询。',
          combinations: [
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            'ratio：1:1、3:4、16:9、4:3、9:16、21:9',
            'seedance2.0_vip：video_resolution 可选 720p 或 1080p；duration 4-15 秒',
            '其余模型：video_resolution 仅 720p；duration 4-15 秒',
          ],
          flags: [
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            { flag: '--duration int', help: '视频时长（秒），支持范围 4-15（默认 5）' },
            { flag: '--ratio string', help: '支持值：1:1、3:4、16:9、4:3、9:16、21:9' },
            {
              flag: '--video_resolution string',
              help: '按模型支持：seedance2.0_vip 可选 720p 或 1080p；其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini；默认 seedance2.0fast',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '默认 model_version 为 seedance2.0fast。',
            '省略 --video_resolution 时使用模型默认分辨率；省略 --ratio 时使用默认画幅。',
            '部分高内容安全风险模型首次使用前，可能需要先在 Dreamina Web 端完成授权确认；若返回 AigcComplianceConfirmationRequired，请先完成授权后重试。',
          ],
          examples: ['dreamina text2video --prompt="a cat running" --duration=5'],
        },
        {
          name: 'multimodal2video',
          summary:
            '上传本地图片、视频与音频后，提交即梦旗舰多模态视频生成模式，对应网页端「全能参考」（All-around reference，原名 ref2video）功能。这是 CLI 目前开放的最强视频生成模式，支持全方位参考素材，支持 Seedance 2.0 全系与 seedance2.0mini。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '输入：--image、--video、--audio 任意组合；至少需要一个 --image 或 --video',
            'audio 输入时长必须为 2-15 秒',
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            'ratio：1:1、3:4、16:9、4:3、9:16、21:9',
            'seedance2.0_vip：video_resolution 可选 720p 或 1080p；其余模型仅 720p',
            'duration：4-15 秒',
          ],
          flags: [
            { flag: '--image stringArray', help: '每个本地输入图片路径重复一次' },
            { flag: '--video stringArray', help: '每个本地输入视频路径重复一次' },
            { flag: '--audio stringArray', help: '每个本地输入音频路径重复一次' },
            { flag: '--prompt string', help: '可选的多模态编辑提示词' },
            { flag: '--duration int', help: '视频时长（秒），支持范围 4-15（默认 5）' },
            { flag: '--ratio string', help: '支持值：1:1、3:4、16:9、4:3、9:16、21:9' },
            {
              flag: '--video_resolution string',
              help: '按模型支持：seedance2.0_vip 可选 720p 或 1080p；其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '本地文件会在提交前自动上传。',
            '输入数量限制：image<=9、video<=3、audio<=3。',
            '部分高内容安全风险模型首次使用前，可能需要先在 Dreamina Web 端完成授权确认；若返回 AigcComplianceConfirmationRequired，请先完成授权后重试。',
          ],
          examples: [
            'dreamina multimodal2video --image ./input.png --prompt="turn this into a cinematic shot"',
            'dreamina multimodal2video --image ./input.png --audio ./music.mp3 --model_version=seedance2.0fast --duration=5',
            'dreamina multimodal2video --image ./input.png --video ./ref.mp4 --audio ./music.mp3 --model_version=seedance2.0fast --duration=5',
          ],
        },
        {
          name: 'image2video',
          summary:
            '上传一张本地图片后提交即梦图生视频任务。多图叙事请用 multiframe2video；全参考混合素材生成请用 multimodal2video。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '基础用法：--image + --prompt',
            '高级控制：--duration、--video_resolution、--model_version 任意组合',
            '高级 model_version：3.0、3.0fast、3.0pro、3.0_fast、3.0_pro、3.5pro、3.5_pro、seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            'seedance2.0_vip：video_resolution 可选 720p 或 1080p；其余模型仅 720p',
            'ratio 由输入图片推断，本命令不设置该参数',
          ],
          flags: [
            { flag: '--image string', help: '本地首帧图片路径' },
            { flag: '--prompt string', help: '生成提示词' },
            {
              flag: '--duration int',
              help: '仅高级控制；按模型支持时长：3.0/3.0fast/3.0pro 为 3-10，3.5pro 为 4-12，seedance2.0 全系/seedance2.0mini 为 4-15（默认 5）',
            },
            {
              flag: '--video_resolution string',
              help: '仅高级控制；按模型支持：seedance2.0_vip 可选 720p 或 1080p；其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '仅高级控制；支持值：3.0、3.0fast、3.0pro、3.0_fast、3.0_pro、3.5pro、3.5_pro、seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '省略高级控制参数时走默认图生视频路径。',
            'duration、model_version、video_resolution 必须以受支持的组合同时提供。',
            '部分高内容安全风险模型首次使用前，可能需要先在 Dreamina Web 端完成授权确认；若返回 AigcComplianceConfirmationRequired，请先完成授权后重试。',
          ],
          examples: ['dreamina image2video --image=./first.png --prompt="camera push in"'],
        },
        {
          name: 'frames2video',
          summary:
            '上传两张本地图片作为首帧与尾帧，提交即梦视频生成任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：3.0、3.5pro、seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini',
            'seedance2.0_vip：video_resolution 可选 720p 或 1080p；duration 4-15 秒',
            '3.0：video_resolution 720p；duration 3-10 秒',
            '3.5pro：video_resolution 720p；duration 4-12 秒',
            '其余 seedance2.0 模型：video_resolution 720p；duration 4-15 秒',
          ],
          flags: [
            { flag: '--first string', help: '本地首帧图片路径' },
            { flag: '--last string', help: '本地尾帧图片路径' },
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--duration int',
              help: '视频时长（秒），支持范围：3.0 为 3-10，3.5pro 为 4-12，seedance2.0 全系/seedance2.0mini 为 4-15（默认 5）',
            },
            {
              flag: '--video_resolution string',
              help: '按模型支持：seedance2.0_vip 可选 720p 或 1080p；其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：3.0、3.5pro、seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini；默认 seedance2.0fast',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'ratio 由首帧图片尺寸推断。',
            '默认 model_version 为 seedance2.0fast；省略 --video_resolution 时使用模型默认分辨率。',
            '部分高内容安全风险模型首次使用前，可能需要先在 Dreamina Web 端完成授权确认；若返回 AigcComplianceConfirmationRequired，请先完成授权后重试。',
          ],
          examples: [
            'dreamina frames2video --first=./start.png --last=./end.png --prompt="season changes"',
          ],
        },
        {
          name: 'multiframe2video',
          summary:
            '上传多张本地图片，提交即梦智能多帧视频任务，生成连贯的视觉叙事。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '输入：2-20 张图片',
            '恰好 2 张图：使用简写 --prompt 与可选 --duration',
            '3 张及以上：每个转场片段重复一次 --transition-prompt，描述上一帧如何演变到下一帧',
            '每个转场片段重复一次 --transition-duration；省略时每段默认 3 秒',
          ],
          flags: [
            { flag: '--images strings', help: '本地参考图片路径列表' },
            { flag: '--prompt string', help: '恰好 2 张图片时使用的简写提示词' },
            {
              flag: '--duration float',
              help: '恰好 2 张图片时的简写转场时长（秒）；后端将每段限制在 [0.5, 8] 且要求总时长 >= 2（默认 3）',
            },
            {
              flag: '--transition-prompt stringArray',
              help: '每个转场片段重复一次；N 张图片需提供 N-1 条提示词',
            },
            {
              flag: '--transition-duration stringArray',
              help: '每个转场片段重复一次（秒）；N 张图片需提供 N-1 个时长，省略时每段默认 3 秒',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '面向多图故事生成，不是完整的多模态编辑。',
            'N 张图片对应 N-1 个转场。',
            'ratio 由第一张图片推断。',
            '本命令不支持 model_version 与 video_resolution 覆盖。',
            '每段时长限制在 [0.5, 8] 秒，且总时长必须 >= 2 秒。',
          ],
          examples: [
            'dreamina multiframe2video --images ./a.png,./b.png --prompt="character turns around"',
            'dreamina multiframe2video --images ./a.png,./b.png,./c.png --transition-prompt="turn from A to B" --transition-prompt="turn from B to C"',
          ],
        },
      ],
    },
    {
      title: '图像生成与放大',
      commands: [
        {
          name: 'text2image',
          summary: '提交即梦文生图任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：3.0、3.1、4.0、4.1、4.5、4.6、4.7、5.0',
            'ratio：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16',
            '3.0/3.1：resolution_type 可选 1k 或 2k',
            '4.0/4.1/4.5/4.6/4.7/5.0：resolution_type 可选 2k 或 4k',
          ],
          flags: [
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            { flag: '--ratio string', help: '支持值：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16' },
            {
              flag: '--resolution_type string',
              help: '按模型支持：3.0/3.1 可选 1k 或 2k；4.0/4.1/4.5/4.6/4.7/5.0 可选 2k 或 4k；省略时使用模型默认',
            },
            {
              flag: '--model_version string',
              help: '支持值：3.0、3.1、4.0、4.1、4.5、4.6、4.7、5.0',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: ['省略 --model_version 时使用默认模型；省略 --resolution_type 时使用模型默认分辨率。'],
          examples: ['dreamina text2image --prompt="a cat portrait" --ratio=1:1 --resolution_type=2k'],
        },
        {
          name: 'image2image',
          summary: '上传 1-10 张本地图片后提交即梦图生图任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：4.0、4.1、4.5、4.6、4.7、5.0',
            'ratio：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16',
            'resolution_type：2k、4k',
          ],
          flags: [
            { flag: '--images strings', help: '本地输入图片路径列表' },
            { flag: '--prompt string', help: '编辑提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            { flag: '--ratio string', help: '支持值：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16' },
            {
              flag: '--resolution_type string',
              help: '支持值：2k、4k；省略时使用模型默认',
            },
            {
              flag: '--model_version string',
              help: '支持值：4.0、4.1、4.5、4.6、4.7、5.0',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'image2image 不支持 1k。',
            '省略 --model_version 时使用默认模型；省略 --resolution_type 时使用模型默认分辨率。',
            '一次最多上传 10 张图片，否则可能导致生图失败。',
          ],
          examples: ['dreamina image2image --images ./input.png --prompt="turn into watercolor"'],
        },
        {
          name: 'image_upscale',
          summary: '上传一张本地图片后提交即梦图像放大任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'resolution_type：2k、4k、8k',
            '2k 对非 VIP 用户可用；4k 与 8k 需要 VIP',
          ],
          flags: [
            { flag: '--image string', help: '本地输入图片路径' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--resolution_type string',
              help: '支持值：2k、4k、8k；4k 与 8k 需要 VIP',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          examples: ['dreamina image_upscale --image=./input.png --resolution_type=4k'],
        },
      ],
    },
    {
      title: '会话管理',
      commands: [
        {
          name: 'session',
          summary:
            '管理 Dreamina 会话（创建、列表、搜索、重命名、删除）。会话是组织创作历史的容器；所有生成命令都接受 --session=<id>，可将任务提交到指定会话。',
          flags: [
            { flag: 'session create [name]', help: '创建新会话（自动命名或自定义名称）' },
            { flag: 'session list', help: '列出最近的会话（别名 ls）' },
            { flag: 'session search <name>', help: '按名称查找会话 ID（别名 find）' },
            { flag: 'session rename <id> <name>', help: '重命名会话（别名 update）' },
            { flag: 'session delete <id>', help: '删除会话（别名 rm）' },
          ],
          notes: [
            '所有 session 命令都需要先登录（先运行 dreamina login）。',
            '会话 0 是默认会话，不能重命名或删除。',
            '删除会话会将其中的历史安全地移回默认会话。',
            '会话名称去除首尾空格后须为 1-50 个字符。',
            '列表默认返回 30 条；-n 由用户指定，上限 100。',
          ],
          examples: [
            'dreamina session create',
            'dreamina session create "My Video Project"',
            'dreamina session list',
            'dreamina session ls -n 100',
            'dreamina session search "Video"',
            'dreamina session rename 10086 "New Project Name"',
            'dreamina session rm 10086',
          ],
        },
      ],
    },
    {
      title: '其他内置命令',
      commands: [
        {
          name: 'version',
          summary: '输出构建版本与提交信息。',
          flags: [],
          examples: ['dreamina version'],
        },
        {
          name: 'help',
          summary: '查看任意命令的帮助。',
          flags: [],
          examples: ['dreamina help', 'dreamina <subcommand> -h'],
        },
      ],
    },
  ],
};

export function getJimengModelOption(value) {
  return jimengModelOptions.find((option) => option.value === value) || jimengModelOptions[0];
}

export function calculateCreditCost(model, durations) {
  const option = getJimengModelOption(model);
  return durations.reduce((sum, duration) => (
    sum + Math.max(Math.ceil(Number(duration || 0) / 5), 1) * option.pricePer5
  ), 0);
}
