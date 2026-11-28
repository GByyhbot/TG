"""管理台视图层包（Phase 3）：admin.py 的 HTML 渲染函数按页拆分至此。

admin.py 通过本包 re-export 维持既有 import 面貌（app.admin.render_* 与
app.views.X.render_* 等价），admin_web 与测试无需破坏性修改。
"""
from .shell import (  # noqa: F401
    ADMIN_CSS_VERSION,
    ADMIN_DIALOG_JS_VERSION,
    ADMIN_JS_VERSION,
    ADMIN_TABS_JS_VERSION,
    TOKENS_CSS_VERSION,
    UI_CSS_VERSION,
    UI_HTTP_JS_VERSION,
    UI_THEME_JS_VERSION,
    _confirm_attr,
    _field_mark,
    esc,
    field_error_attrs,
    parse_field_error,
    page_script,
    render_field_error,
    render_navigation,
    render_notice,
    render_shell,
)
from .dashboard import (  # noqa: F401
    BACKEND_TEXT_MAP,
    _render_dashboard,
    backend_text,
    render_page,
)
from .categories import (  # noqa: F401
    _build_category_rows,
    _category_row_html,
    _render_categories_section,
    _rule_value,
    render_categories_page,
)
from .ai import (  # noqa: F401
    render_ai_classify_page,
    render_ai_queue,
    render_ai_validation_section,
)
from .tools import (  # noqa: F401
    _read_public_api_key,
    _render_api_panel,
    _render_cleanup_section,
    _tag_rule_fields,
    render_api_page,
    render_export_page,
    render_junk_page,
    render_stats_page,
    render_tag_rules_page,
)
