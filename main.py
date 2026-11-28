import asyncio
import base64
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from langgraph.graph import StateGraph, END
import uvicorn

from state import AgentState
from agents import (
    agent_1_visual, agent_2_router, agent_3_fusion,
    agent_4_report, agent_5_critic
)

# ============================================
# 1. 定义 FastAPI 应用（放在工作流之前）
# ============================================
app = FastAPI(title="医学影像报告生成API")

# ============================================
# 2. 配置 CORS 中间件（允许前端跨域访问）
# ============================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],           # 开发阶段允许所有来源
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================
# 3. 构建 LangGraph 工作流
# ============================================
builder = StateGraph(AgentState)

builder.add_node("visual", agent_1_visual)
builder.add_node("router", agent_2_router)
builder.add_node("fuse", agent_3_fusion)
builder.add_node("report", agent_4_report)
builder.add_node("critic", agent_5_critic)

builder.set_entry_point("visual")
builder.add_edge("visual", "router")
builder.add_edge("router", "fuse")


def decide_after_fuse(state: AgentState):
    return state.get("next_step", "report")


builder.add_conditional_edges(
    "fuse",
    decide_after_fuse,
    {
        "report": "report",
        "end": END
    }
)

builder.add_edge("report", "critic")


def decide_after_critic(state: AgentState):
    return state.get("next_step", "end")


builder.add_conditional_edges(
    "critic",
    decide_after_critic,
    {
        "report": "report",
        "end": END
    }
)

# 编译工作流（保存在变量中，供接口调用）
workflow = builder.compile()

# ============================================
# 4. 定义请求/响应模型
# ============================================
class GenerateRequest(BaseModel):
    image: str          # Base64 编码的图片（前端传来）
    patientId: str      # 患者病历号


class GenerateResponse(BaseModel):
    code: int
    message: str
    data: dict


# ============================================
# 5. 核心接口：生成报告
# ============================================
@app.post("/api/generate")
async def generate_report(request: GenerateRequest):
    try:
        print(f"📥 收到患者 {request.patientId} 的报告请求")

        # 5.1 将 Base64 转为临时图片文件（Agent 需要读取文件路径）
        image_data = base64.b64decode(request.image)
        temp_filename = f"temp_{uuid.uuid4().hex[:8]}.jpg"
        temp_filepath = f"./uploads/{temp_filename}"

        import os
        os.makedirs("./uploads", exist_ok=True)
        with open(temp_filepath, "wb") as f:
            f.write(image_data)

        print(f"📁 临时图片已保存: {temp_filepath}")

        # 5.2 初始化 Agent 状态
        initial_state = AgentState(
            image_path=temp_filepath,
            next_step="start"
        )

        # 5.3 运行多 Agent 工作流
        final_state = await workflow.ainvoke(initial_state)

        # 5.4 提取最终报告
        final_report = final_state.get("final_report", "")

        # 5.5 解析报告内容（假设格式为「影像所见：xxx / 诊断意见：xxx」）
        findings = ""
        diagnosis = ""
        if final_report:
            for line in final_report.split("\n"):
                if "影像所见" in line or "影像发现" in line:
                    findings = line.split("：")[-1].strip() if "：" in line else line
                elif "诊断意见" in line or "诊断结论" in line:
                    diagnosis = line.split("：")[-1].strip() if "：" in line else line

        if not findings and not diagnosis:
            findings = final_report[:200] if len(final_report) > 200 else final_report
            diagnosis = "详见影像所见"

        # 5.6 生成 DICOM 序列号（模拟）
        dicom_uid = f"1.2.826.0.1.3680043.2.1125.{uuid.uuid4().hex[:12]}"

        # 5.7 返回成功响应
        return {
            "code": 200,
            "message": "报告生成成功",
            "data": {
                "findings": findings,
                "diagnosis": diagnosis,
                "dicomUid": dicom_uid
            }
        }

    except Exception as e:
        print(f"❌ 生成报告失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"AI处理失败: {str(e)}")


# ============================================
# 6. 健康检查接口
# ============================================
@app.get("/api/health")
async def health_check():
    return {"status": "ok", "message": "服务运行正常"}


# ============================================
# 7. 命令行入口（本地调试用）
# ============================================
async def main_cli():
    print("\n" + "=" * 50)
    img_path = input("📷 请拖入或粘贴图片路径（直接回车使用默认测试图）: ").strip().strip('"')
    if not img_path:
        img_path = "test_chest_xray.dcm"
        print(f"🔁 使用默认路径: {img_path}")

    initial_state = AgentState(image_path=img_path, next_step="start")
    print("\n🚀 多Agent医学报告系统启动...\n")

    final_state = await workflow.ainvoke(initial_state)

    if final_state.get("final_report"):
        print("\n" + "=" * 40)
        print("✅ 最终生成的报告：")
        print(final_state["final_report"])
        print("=" * 40)
    else:
        print("\n⚠ 报告未生成，请检查上方日志中的错误信息。")


if __name__ == "__main__":
    # 默认启动 Web 服务
    uvicorn.run(app, host="0.0.0.0", port=8000)
