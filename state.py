from typing import TypedDict, List, Optional
from typing import Annotated
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    image_path: str                          # 输入的图片路径
    image_base64: Optional[str]              # 图片的 Base64 编码（供模型调用）
    findings: Optional[str]                  # Agent1（影像员）输出
    diagnosis: Optional[str]                 # Agent3（融合/诊断官）输出
    draft_report: Optional[str]              # Agent4（报告生成）输出
    feedback: Optional[str]                  # Agent5（质控员）输出
    final_report: Optional[str]              # 最终确认的报告
    messages: Annotated[List, add_messages]  # 记录对话历史
    next_step: str                           # 控制流程走向
