import os
import enum
from datetime import datetime

from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Enum, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

Base = declarative_base()

# ==================== 数据库连接配置 ====================
# 通过环境变量 DATABASE_URL 配置，默认使用本地 SQLite，开箱即可运行。
# MySQL 示例（请写在 .env 里，不要硬编码进代码）：
#   DATABASE_URL=mysql+pymysql://<user>:<password>@localhost:3306/medical_reports?charset=utf8mb4
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./medical_reports.db")

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(
        DATABASE_URL,
        pool_size=10,
        max_overflow=20,
        pool_recycle=3600,
        echo=False,
    )
# ==========================================================

SessionLocal = sessionmaker(bind=engine)


class UserRole(str, enum.Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    password = Column(String(100), nullable=False)
    full_name = Column(String(50), nullable=False)
    id_card = Column(String(18), nullable=True)
    role = Column(Enum(UserRole), default=UserRole.PATIENT)
    employee_id = Column(String(20), nullable=True)
    patient_id = Column(String(50), nullable=True)  # 病历号
    created_at = Column(DateTime, default=datetime.now)


class ReportRecord(Base):
    __tablename__ = "reports"
    id = Column(Integer, primary_key=True)
    patient_id = Column(String(50), nullable=True)
    doctor_id = Column(Integer, nullable=True)
    patient_name = Column(String(50))
    image_path = Column(String(200), nullable=True)
    dicom_sn = Column(String(64), nullable=True)  # DICOM 序列号
    findings = Column(Text)
    diagnosis = Column(Text)
    final_report = Column(Text)
    status = Column(String(20), default="pending")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class VerificationCode(Base):
    __tablename__ = "verification_codes"
    id = Column(Integer, primary_key=True)
    phone = Column(String(20), nullable=False)
    code = Column(String(10), nullable=False)
    is_used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)
    expires_at = Column(DateTime)


# 创建所有表
Base.metadata.create_all(engine)


def init_db():
    """首次启动时写入两个演示账号，方便直接登录体验"""
    db = SessionLocal()
    if db.query(User).count() == 0:
        doctor = User(
            username="13800138000",
            password="12345678",
            full_name="张医生",
            role=UserRole.DOCTOR,
            employee_id="D20260001",
        )
        patient = User(
            username="13900139000",
            password="12345678",
            full_name="王一",
            id_card="110101199001011234",
            role=UserRole.PATIENT,
        )
        db.add_all([doctor, patient])
        db.commit()
        print("✅ 已创建演示账号")
    else:
        print(f"✅ 数据库已有 {db.query(User).count()} 个用户，跳过初始化")
    db.close()


init_db()
