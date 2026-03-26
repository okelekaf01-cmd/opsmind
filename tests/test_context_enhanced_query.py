from src.services.context_manager import ContextManager


def test_build_enhanced_query_does_not_leak_recent_intent_labels(tmp_path):
    db_path = tmp_path / "opsmind.db"
    cm = ContextManager(db_path=str(db_path))
    session_id = cm.current_session_id

    cm.add_message("user", "你好", session_id=session_id)
    cm.add_message("assistant", "你好呀", intent="CHAT", session_id=session_id)
    cm.add_message("user", "谢谢", session_id=session_id)
    cm.add_message("assistant", "不客气", intent="CHAT", session_id=session_id)

    enhanced = cm.build_enhanced_query("分析本月销售趋势", session_id=session_id)

    assert "最近对话类型" not in enhanced
    assert "CHAT" not in enhanced
    assert enhanced.endswith("分析本月销售趋势")


def test_build_enhanced_query_keeps_real_context_hints(tmp_path):
    db_path = tmp_path / "opsmind.db"
    cm = ContextManager(db_path=str(db_path))
    session_id = cm.current_session_id

    file_path = tmp_path / "report.csv"
    file_path.write_text("月份,销售额\n1月,100\n", encoding="utf-8")
    cm.set_session_file(session_id, str(file_path))

    cm.db.update_context_summary(session_id, "之前用户上传了月度销售报表，并希望继续按月份维度分析。")

    enhanced = cm.build_enhanced_query("继续看看环比", session_id=session_id)

    assert "已上传数据文件" in enhanced
    assert "之前对话摘要" in enhanced
    assert enhanced.endswith("继续看看环比")
