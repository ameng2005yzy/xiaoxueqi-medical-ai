from sqlalchemy import text
from fastapi.responses import FileResponse
import base64
import uuid
import os
from datetime import datetime, timedelta
from pydantic import BaseModel
from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from typing import Optional
import shutil
import random
import string

from database import SessionLocal, User, ReportRecord, VerificationCode, UserRole
from sqlalchemy.orm import Session

# Agent 核心
from main import workflow as agent_app
from state import AgentState

report_storage = {}
api = FastAPI(title="医学影像报告生成完整业务API")

# CORS
api.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- 请求模型 ----------
class RegisterRequest(BaseModel):
    name: str
    idNumber: Optional[str] = None
    phone: str
    code: str
    password: str
    confirmPwd: str
    role: str
    workId: Optional[str] = None
    patientId: Optional[str] = None


class LoginRequest(BaseModel):
    username: str
    password: str
    role: str


class SendCodeRequest(BaseModel):
    phone: str


class SaveHistoryRequest(BaseModel):
    patient_id: str
    doctor_id: Optional[int] = None
    patient_name: str
    report: str
    findings: str
    diagnosis: str


class ReviewRequest(BaseModel):
    action: str  # "approved" 或 "rejected"
    doctor_id: int


class EditReportRequest(BaseModel):
    findings: str
    diagnosis: str
    final_report: str


# ---------- 数据库依赖 ----------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================
#  1. 发送验证码
# ============================================================
@api.post("/api/send_code")
async def send_code(req: SendCodeRequest, db: Session = Depends(get_db)):
    code = "".join(random.choices(string.digits, k=6))
    expires_at = datetime.now() + timedelta(minutes=5)
    vc = VerificationCode(phone=req.phone, code=code, expires_at=expires_at)
    db.add(vc)
    db.commit()
    print(f"[验证码] 已发送至 {req.phone}: {code}（测试环境放行）")
    return {"status": "success", "message": "验证码已发送"}


# ============================================================
#  2. 注册
# ============================================================
@api.post("/api/register")
async def register(req: RegisterRequest, db: Session = Depends(get_db)):
    print("=" * 60)
    print("[注册] 收到注册请求！")
    print(f"   手机号: {req.phone}")
    print(f"   姓名: {req.name}")
    print(f"   角色: {req.role}")
    print(f"   工号: {req.workId}")
    print(f"   病历号: {req.patientId}")
    print("=" * 60)

    try:
        if req.password != req.confirmPwd:
            raise HTTPException(status_code=400, detail="两次密码输入不一致")
        if len(req.password) < 8:
            raise HTTPException(status_code=400, detail="密码至少8位")

        existing = db.query(User).filter(User.username == req.phone).first()
        if existing:
            raise HTTPException(status_code=400, detail="该手机号已注册")

        if req.role not in ["patient", "doctor"]:
            raise HTTPException(status_code=400, detail="角色必须为 patient 或 doctor")

        if req.role == "doctor" and not req.workId:
            raise HTTPException(status_code=400, detail="医生必须填写工号")

        patient_id = None
        if req.role == "patient":
            if req.patientId and req.patientId.strip():
                patient_id = req.patientId.strip()
                existing_patient = db.query(User).filter(User.patient_id == patient_id).first()
                if existing_patient:
                    raise HTTPException(status_code=400, detail="该病历号已被占用，请重新输入")
            else:
                patient_id = "P" + datetime.now().strftime("%Y%m%d%H%M%S") + str(random.randint(1000, 9999))
        else:
            patient_id = None

        new_user = User(
            username=req.phone,
            password=req.password,
            full_name=req.name,
            id_card=req.idNumber,
            role=UserRole(req.role),
            employee_id=req.workId if req.role == "doctor" else None,
            patient_id=patient_id,
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        print(f"[注册] 成功！用户 ID: {new_user.id}, 病历号: {patient_id}")
        print("=" * 60)

        return {
            "code": 200,
            "message": "注册成功",
            "data": {
                "userId": new_user.id,
                "fullName": new_user.full_name,
                "role": new_user.role.value,
                "patientId": patient_id,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"[注册] 异常: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"注册失败: {str(e)}")


# ============================================================
#  3. 登录
# ============================================================
@api.post("/api/login")
async def login(req: LoginRequest, db: Session = Depends(get_db)):
    print(f"[登录] 尝试登录: {req.username}, 角色: {req.role}")

    if req.role == "doctor":
        user = db.query(User).filter(
            User.employee_id == req.username,
            User.role == UserRole.DOCTOR,
        ).first()
        if not user:
            print(f"[登录] 医生工号不存在: {req.username}")
            raise HTTPException(status_code=401, detail="该工号未注册，请先注册")
    else:
        user = db.query(User).filter(
            User.username == req.username,
            User.role == UserRole.PATIENT,
        ).first()
        if not user:
            print(f"[登录] 患者手机号不存在: {req.username}")
            raise HTTPException(status_code=401, detail="该手机号未注册，请先注册")

    if user.role.value != req.role:
        print(f"[登录] 角色不匹配: 期望 {req.role}, 实际 {user.role.value}")
        raise HTTPException(status_code=403, detail=f"该账号不是{req.role}，请切换登录方式")

    if user.password != req.password:
        print(f"[登录] 密码错误: {req.username}")
        raise HTTPException(status_code=401, detail="密码错误，请重新输入")

    token = f"{user.id}_{user.username}_{user.role.value}_{datetime.now().timestamp()}"

    print(f"[登录] 成功: {user.full_name} ({user.role.value})")

    return {
        "code": 200,
        "message": "登录成功",
        "data": {
            "token": token,
            "userId": user.id,
            "fullName": user.full_name,
            "username": user.username,
            "role": user.role.value,
            "patientId": user.patient_id,
            "employeeId": user.employee_id,
        },
    }


# ============================================================
#  4. 获取当前用户信息
# ============================================================
@api.get("/api/user/info")
async def get_user_info(token: str, db: Session = Depends(get_db)):
    try:
        user_id = int(token.split("_")[0])
    except Exception:
        raise HTTPException(status_code=401, detail="无效的 token")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    return {
        "id": user.id,
        "full_name": user.full_name,
        "phone": user.username,
        "role": user.role.value,
        "employee_id": user.employee_id,
        "patient_id": user.patient_id,
        "id_card": user.id_card,
    }


# ============================================================
#  5. 生成报告（表单上传，保留兼容）
# ============================================================
@api.post("/generate_report")
async def generate_report(
    file: UploadFile = File(...),
    patient_id: str = Form(...),
    doctor_id: Optional[int] = Form(None),
):
    temp_path = f"temp_{file.filename}"
    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        initial_state = AgentState(image_path=temp_path, next_step="start")
        final_state = await agent_app.ainvoke(initial_state)

        if final_state.get("final_report"):
            return {
                "status": "success",
                "report": final_state["final_report"],
                "findings": final_state.get("findings", ""),
                "diagnosis": final_state.get("diagnosis", ""),
            }
        raise HTTPException(status_code=500, detail="报告生成失败")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


# ============================================================
#  6. 保存报告到历史
# ============================================================
@api.post("/api/save_history")
async def save_history(req: SaveHistoryRequest, db: Session = Depends(get_db)):
    report = ReportRecord(
        patient_id=req.patient_id,
        doctor_id=req.doctor_id,
        patient_name=req.patient_name,
        findings=req.findings,
        diagnosis=req.diagnosis,
        final_report=req.report,
        status="pending",
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return {"status": "success", "report_id": report.id}


# ============================================================
#  7. 获取患者的历史报告列表（只显示审核通过的）
# ============================================================
@api.get("/api/history")
async def get_history(patient_id: str, db: Session = Depends(get_db)):
    reports = db.query(ReportRecord).filter(
        ReportRecord.patient_id == patient_id,
        ReportRecord.status == "approved",
    ).order_by(ReportRecord.created_at.desc()).all()

    return {
        "history": [
            {
                "id": r.id,
                "patient_name": r.patient_name,
                "findings": r.findings[:100] + "..." if len(r.findings) > 100 else r.findings,
                "status": r.status,
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M"),
                "dicom_sn": r.dicom_sn,
            }
            for r in reports
        ]
    }


# ============================================================
#  8. 获取报告详情
# ============================================================
@api.get("/api/report/{report_id}")
async def get_report_detail(report_id: int, db: Session = Depends(get_db)):
    report = db.query(ReportRecord).filter(ReportRecord.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")

    return {
        "id": report.id,
        "patient_id": report.patient_id,
        "patient_name": report.patient_name,
        "dicom_sn": report.dicom_sn if hasattr(report, "dicom_sn") else None,
        "findings": report.findings,
        "diagnosis": report.diagnosis,
        "final_report": report.final_report,
        "status": report.status,
        "created_at": report.created_at.strftime("%Y-%m-%d %H:%M") if report.created_at else None,
    }


# ============================================================
#  9. 审核报告（医生）
# ============================================================
@api.put("/api/reports/{report_id}/review")
async def review_report(
    report_id: int,
    req: ReviewRequest,
    db: Session = Depends(get_db),
):
    report = db.query(ReportRecord).filter(ReportRecord.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")

    if req.action not in ["approved", "rejected"]:
        raise HTTPException(status_code=400, detail="action 必须为 'approved' 或 'rejected'")

    report.status = req.action
    report.doctor_id = req.doctor_id
    db.commit()
    db.refresh(report)

    return {"status": "success", "report_id": report.id, "new_status": report.status}


# ============================================================
#  10. 医生编辑报告（修改内容，状态变为 edited）
# ============================================================
@api.put("/api/reports/{report_id}/edit")
async def edit_report(
    report_id: int,
    req: EditReportRequest,
    db: Session = Depends(get_db),
):
    report = db.query(ReportRecord).filter(ReportRecord.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")

    report.findings = req.findings
    report.diagnosis = req.diagnosis
    report.final_report = req.final_report
    report.status = "edited"
    report.updated_at = datetime.now()
    db.commit()
    db.refresh(report)

    return {
        "code": 200,
        "message": "报告修改成功，请重新审核",
        "data": {"report_id": report.id, "status": report.status},
    }


# ============================================================
#  11. 医生获取患者列表
# ============================================================
@api.get("/api/patients")
async def get_patients(keyword: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(User).filter(User.role == UserRole.PATIENT)

    if keyword and keyword.strip():
        search = f"%{keyword.strip()}%"
        query = query.filter(
            (User.full_name.like(search)) | (User.patient_id.like(search))
        )
        print(f"[患者列表] 搜索关键词: {keyword}")

    patients = query.all()
    print(f"[患者列表] 找到 {len(patients)} 名患者")

    result = []
    for p in patients:
        latest_report = db.query(ReportRecord).filter(
            ReportRecord.patient_id == p.patient_id
        ).order_by(ReportRecord.created_at.desc()).first()

        result.append({
            "id": p.id,
            "name": p.full_name,
            "patientId": p.patient_id or f"P{p.id:08d}",
            "lastReportDate": latest_report.created_at.strftime("%Y-%m-%d") if latest_report else None,
        })

    return {
        "code": 200,
        "message": f"获取患者列表成功，共 {len(result)} 人",
        "data": result,
    }


# ============================================================
#  12. 患者获取自己的报告（只显示审核通过的）
# ============================================================
@api.get("/api/patient/reports")
async def get_patient_reports(patient_id: str, db: Session = Depends(get_db)):
    reports = db.query(ReportRecord).filter(
        ReportRecord.patient_id == patient_id,
        ReportRecord.status == "approved",
    ).order_by(ReportRecord.created_at.desc()).all()

    return {
        "reports": [
            {
                "id": r.id,
                "findings": r.findings,
                "diagnosis": r.diagnosis,
                "final_report": r.final_report,
                "status": r.status,
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M"),
                "dicom_sn": r.dicom_sn,
            }
            for r in reports
        ]
    }


# ============================================================
#  13. 生成报告（接收 Base64，调用 Agent）
# ============================================================
class GenerateRequest(BaseModel):
    image: str
    patientId: str


@api.post("/api/generate")
async def generate_report_from_base64(request: GenerateRequest, db: Session = Depends(get_db)):
    print(f"[生成报告] 收到患者病历号 {request.patientId} 的报告请求")
    temp_filepath = None
    try:
        # 1. 根据病历号查询患者
        patient_user = db.query(User).filter(User.patient_id == request.patientId).first()
        if not patient_user:
            raise HTTPException(status_code=404, detail=f"未找到病历号为 {request.patientId} 的患者")
        patient_name = patient_user.full_name

        # 2. 保存上传的图片
        image_data = base64.b64decode(request.image)
        os.makedirs("./uploads", exist_ok=True)
        temp_filename = f"temp_{uuid.uuid4().hex[:8]}.jpg"
        temp_filepath = f"./uploads/{temp_filename}"
        with open(temp_filepath, "wb") as f:
            f.write(image_data)
        print(f"[生成报告] 临时图片已保存: {temp_filepath}")

        # 3. 调用 Agent 推理
        initial_state = AgentState(image_path=temp_filepath, next_step="start")
        final_state = await agent_app.ainvoke(initial_state)
        final_report = final_state.get("final_report", "")
        if not final_report:
            raise HTTPException(status_code=500, detail="Agent 未生成报告")

        # 4. 解析 findings 和 diagnosis
        findings = ""
        diagnosis = ""
        lines = final_report.split("\n")
        findings_tag = "【影像所见】"
        diagnosis_tag = "【诊断意见】"
        findings_idx = -1
        diagnosis_idx = -1
        for i, line in enumerate(lines):
            if findings_tag in line:
                findings_idx = i
            elif diagnosis_tag in line:
                diagnosis_idx = i
        if findings_idx != -1:
            end_idx = diagnosis_idx if diagnosis_idx != -1 else len(lines)
            content_lines = []
            for i in range(findings_idx + 1, end_idx):
                line = lines[i].strip()
                if line:
                    content_lines.append(line)
            findings = "\n".join(content_lines)
            if not findings:
                tag_line = lines[findings_idx]
                if "：" in tag_line:
                    findings = tag_line.split("：", 1)[-1].strip()
                elif ":" in tag_line:
                    findings = tag_line.split(":", 1)[-1].strip()
                else:
                    findings = tag_line
        if not findings:
            for line in lines:
                if "所见" in line and ("：" in line or ":" in line):
                    if "：" in line:
                        findings = line.split("：", 1)[-1].strip()
                    else:
                        findings = line.split(":", 1)[-1].strip()
                    break
            if not findings:
                findings = final_report

        if diagnosis_idx != -1:
            content_lines = []
            for i in range(diagnosis_idx + 1, len(lines)):
                line = lines[i].strip()
                if line:
                    content_lines.append(line)
            diagnosis = "\n".join(content_lines)
            if not diagnosis:
                tag_line = lines[diagnosis_idx]
                if "：" in tag_line:
                    diagnosis = tag_line.split("：", 1)[-1].strip()
                elif ":" in tag_line:
                    diagnosis = tag_line.split(":", 1)[-1].strip()
                else:
                    diagnosis = tag_line
        if not diagnosis:
            for line in lines:
                if "诊断" in line and ("：" in line or ":" in line):
                    if "：" in line:
                        diagnosis = line.split("：", 1)[-1].strip()
                    else:
                        diagnosis = line.split(":", 1)[-1].strip()
                    break
            if not diagnosis:
                diagnosis = "详见影像所见"

        # 5. 生成 DICOM UID
        dicom_uid = f"1.2.826.0.1.3680043.2.1125.{uuid.uuid4().hex[:12]}"

        # 6. 保存到数据库（patient_id 存病历号，状态 pending）
        new_report = ReportRecord(
            patient_id=request.patientId,
            doctor_id=None,
            patient_name=patient_name,
            findings=findings,
            diagnosis=diagnosis,
            final_report=final_report,
            status="pending",
            dicom_sn=dicom_uid,
            created_at=datetime.now(),
        )
        db.add(new_report)
        db.commit()
        db.refresh(new_report)
        report_db_id = new_report.id

        # 7. 返回给前端
        return {
            "code": 200,
            "message": "报告生成成功",
            "data": {
                "id": report_db_id,
                "findings": findings,
                "diagnosis": diagnosis,
                "dicomUid": dicom_uid,
                "final_report": final_report,
            },
        }

    except Exception as e:
        print(f"[生成报告] 失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"AI处理失败: {str(e)}")
    finally:
        if temp_filepath and os.path.exists(temp_filepath):
            os.remove(temp_filepath)


# ============================================================
#  14. 导出 PDF（仅允许审核通过的报告）
# ============================================================
@api.get("/api/reports/{report_id}/export")
async def export_report_pdf(report_id: int, db: Session = Depends(get_db)):
    report = db.query(ReportRecord).filter(ReportRecord.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="报告未找到")

    if report.status != "approved":
        raise HTTPException(status_code=403, detail="只有审核通过的报告才能导出PDF")

    report_data = {
        "patientId": report.patient_id,
        "patientName": report.patient_name,
        "findings": report.findings,
        "diagnosis": report.diagnosis,
        "dicomUid": report.dicom_sn or "N/A",
        "date": report.created_at.strftime("%Y-%m-%d %H:%M:%S") if report.created_at else "",
    }

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_LEFT, TA_CENTER
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    font_registered = False
    font_name = "Helvetica"
    font_paths = [
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/SimSun.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ]
    for path in font_paths:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("ChineseFont", path))
                font_name = "ChineseFont"
                font_registered = True
                break
            except Exception:
                continue

    pdf_filename = f"report_{report_id}.pdf"
    pdf_filepath = f"./exports/{pdf_filename}"
    os.makedirs("./exports", exist_ok=True)

    doc = SimpleDocTemplate(
        pdf_filepath,
        pagesize=A4,
        leftMargin=50,
        rightMargin=50,
        topMargin=50,
        bottomMargin=50,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "TitleStyle", parent=styles["Title"],
        fontName=font_name if font_registered else "Helvetica",
        fontSize=22, alignment=TA_CENTER, spaceAfter=20,
    )
    info_style = ParagraphStyle(
        "InfoStyle", parent=styles["Normal"],
        fontName=font_name if font_registered else "Helvetica",
        fontSize=12, alignment=TA_LEFT, spaceAfter=6,
    )
    section_style = ParagraphStyle(
        "SectionStyle", parent=styles["Normal"],
        fontName=font_name if font_registered else "Helvetica",
        fontSize=16, alignment=TA_LEFT, spaceAfter=8, spaceBefore=12,
    )
    content_style = ParagraphStyle(
        "ContentStyle", parent=styles["Normal"],
        fontName=font_name if font_registered else "Helvetica",
        fontSize=12, alignment=TA_LEFT, spaceAfter=4, leftIndent=20,
    )

    story = []
    story.append(Paragraph("医学影像诊断报告", title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph(f"患者姓名：{report_data.get('patientName', 'N/A')}", info_style))
    story.append(Paragraph(f"病历号：{report_data.get('patientId', 'N/A')}", info_style))
    story.append(Paragraph(f"DICOM 序列号：{report_data.get('dicomUid', 'N/A')}", info_style))
    story.append(Paragraph(f"检查日期：{report_data.get('date', 'N/A')}", info_style))
    story.append(Spacer(1, 15))

    story.append(Paragraph("【影像所见】", section_style))
    findings = report_data.get("findings", "无")
    for line in findings.split("\n"):
        line = line.strip()
        if line:
            story.append(Paragraph(line, content_style))
    story.append(Spacer(1, 10))

    story.append(Paragraph("【诊断意见】", section_style))
    diagnosis = report_data.get("diagnosis", "无")
    for line in diagnosis.split("\n"):
        line = line.strip()
        if line:
            story.append(Paragraph(line, content_style))
    story.append(Spacer(1, 15))

    story.append(Paragraph(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", info_style))
    story.append(Paragraph("系统自动生成", info_style))

    doc.build(story)

    return FileResponse(
        pdf_filepath,
        media_type="application/pdf",
        filename=f"报告_{report_id}.pdf",
    )


# ============================================================
#  15. 通用搜索接口（患者只返回审核通过的）
# ============================================================
@api.get("/api/search")
async def search_reports(keyword: str, token: str, db: Session = Depends(get_db)):
    print(f"[搜索] 收到搜索请求: keyword={keyword}, token={token[:30]}...")

    try:
        parts = token.split("_")
        if len(parts) < 3:
            raise HTTPException(status_code=401, detail="无效的 token 格式")
        user_id = int(parts[0])
        role = parts[2]
    except Exception as e:
        print(f"[搜索] token 解析失败: {e}")
        raise HTTPException(status_code=401, detail="无效的 token")

    current_user = db.query(User).filter(User.id == user_id).first()
    if not current_user:
        raise HTTPException(status_code=404, detail="用户不存在")

    print(f"[搜索] 当前用户: {current_user.full_name} ({current_user.role.value})")

    query = db.query(
        ReportRecord.id,
        ReportRecord.patient_id,
        ReportRecord.patient_name,
        ReportRecord.findings,
        ReportRecord.diagnosis,
        ReportRecord.final_report,
        ReportRecord.status,
        ReportRecord.created_at,
        ReportRecord.dicom_sn,
    )

    if current_user.role == UserRole.PATIENT:
        query = query.filter(
            ReportRecord.patient_id == current_user.patient_id,
            ReportRecord.status == "approved",
        )
        print(f"[搜索] 患者模式: 仅搜索 patient_id={current_user.patient_id} 且 status=approved")
    else:
        print("[搜索] 医生模式: 搜索所有患者")

    keyword_filter = f"%{keyword}%"
    query = query.filter(
        (ReportRecord.patient_id.like(keyword_filter))
        | (ReportRecord.dicom_sn.like(keyword_filter))
    )

    query = query.order_by(ReportRecord.created_at.desc())
    results = query.all()
    print(f"[搜索] 找到 {len(results)} 条记录")

    data = []
    for row in results:
        data.append({
            "reportId": row.id,
            "patientId": row.patient_id,
            "patientName": row.patient_name,
            "dicomSn": row.dicom_sn,
            "findings": row.findings[:100] + "..." if len(row.findings) > 100 else row.findings,
            "fullReport": row.final_report,
            "status": row.status,
            "createdAt": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else None,
        })

    return {
        "code": 200,
        "message": f"搜索完成，共找到 {len(data)} 条记录",
        "data": data,
    }


# ============================================================
#  启动日志
# ============================================================
print("=" * 60)
print("[启动] 医学影像报告生成 API 服务启动中...")
print("=" * 60)

try:
    db = SessionLocal()
    db.execute(text("SELECT 1"))
    db.close()
    print("[启动] 数据库连接成功")
except Exception as e:
    print(f"[启动] 数据库连接失败: {e}")

print(f"[启动] 已注册路由数量: {len(api.routes)}")
print("=" * 60)
