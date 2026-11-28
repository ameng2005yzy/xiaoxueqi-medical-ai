import os
import base64

from state import AgentState
from dashscope import MultiModalConversation

# ==================== 配置区域 ====================
# 从环境变量读取 DashScope API Key，切勿把 Key 写进代码并提交到仓库
# 本地运行前请设置：DASHSCOPE_API_KEY=sk-xxxxxx
# Windows PowerShell：$env:DASHSCOPE_API_KEY="sk-xxxxxx"
API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
# =====================================================


def encode_image(image_path: str) -> str:
    """将本地图片编码为 base64 字符串"""
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


# 工作流：visual -> fuse -> report -> critic
async def agent_1_visual(state: AgentState):
    """Agent 1: 影像分析员（负责读取图片，为模型准备输入）"""
    print(f"[Agent1 影像员] 正在读取并编码图片: {state['image_path']}")
    try:
        image_base64 = encode_image(state["image_path"])
        return {"image_base64": image_base64, "next_step": "fuse"}
    except FileNotFoundError:
        print(f"[Agent1 影像员] 错误：找不到图片文件 '{state['image_path']}'")
        return {"findings": "图片文件未找到，请检查路径。", "next_step": "end"}


async def agent_2_router(state: AgentState):
    """Agent 2: 医学框架调度员（决定下一步）"""
    print("[Agent2 调度员] 影像分析完成，调度至诊断官进行多模态融合")
    return {"next_step": "fuse"}


async def agent_3_fusion(state: AgentState):
    """Agent 3: 多模态融合诊断官（调用 Qwen-VL 进行分析）"""
    print("[Agent3 诊断官] 正在调用 Qwen-VL 模型分析影像...")

    if not API_KEY:
        return {
            "findings": "未配置模型密钥",
            "diagnosis": "请先设置环境变量 DASHSCOPE_API_KEY 后重试。",
            "next_step": "end",
        }

    prompt = """你是一位经验丰富的放射科医生。请仔细分析这张医学影像，并完成以下任务：
1. **影像所见**：用专业的放射科术语，详细描述影像中的关键发现。
2. **诊断意见**：基于你的发现，给出可能的诊断排序和建议。
请确保输出格式清晰，包含“影像所见”和“诊断意见”两部分。"""

    try:
        messages = [{
            "role": "user",
            "content": [
                {"image": f"data:image/jpeg;base64,{state['image_base64']}"},
                {"text": prompt},
            ],
        }]

        response = MultiModalConversation.call(
            api_key=API_KEY,
            model=os.getenv("QWEN_VL_MODEL", "qwen3-vl-plus"),
            messages=messages,
        )

        if response.status_code == 200:
            result_text = response.output.choices[0].message.content[0]["text"]
            print("[Agent3 诊断官] 模型分析完成。")
            if "影像所见" in result_text and "诊断意见" in result_text:
                parts = result_text.split("诊断意见")
                findings = parts[0].replace("影像所见", "").strip()
                diagnosis = "诊断意见" + parts[1].strip()
            else:
                findings = "模型未按标准格式返回。"
                diagnosis = result_text
            return {"findings": findings, "diagnosis": diagnosis, "next_step": "report"}
        else:
            error_msg = f"API 调用失败，状态码: {response.status_code}，错误信息: {response.message}"
            print(f"[Agent3 诊断官] {error_msg}")
            return {"findings": "模型分析出错", "diagnosis": error_msg, "next_step": "end"}

    except Exception as e:
        error_msg = f"调用模型时发生异常: {str(e)}"
        print(f"[Agent3 诊断官] {error_msg}")
        return {"findings": "模型分析异常", "diagnosis": error_msg, "next_step": "end"}


async def agent_4_report(state: AgentState):
    """Agent 4: 报告生成员（写草稿）"""
    draft = f"【影像所见】\n{state['findings']}\n\n【诊断意见】\n{state['diagnosis']}"
    print("[Agent4 报告员] 报告草稿已生成")
    return {"draft_report": draft, "next_step": "critic"}


async def agent_5_critic(state: AgentState):
    """Agent 5: 反馈质控员（挑错/反思机制）"""
    if "边界欠清" in state["findings"]:
        feedback = "质控警告：结节边界欠清，建议在报告中明确标注'建议短期随访复查'。"
        print(f"[Agent5 质控员] 审核不通过！ {feedback}")
        return {"feedback": feedback, "next_step": "report"}

    print("[Agent5 质控员] 审核通过，报告质量合格。")
    return {"feedback": "审核通过", "final_report": state["draft_report"], "next_step": "end"}
