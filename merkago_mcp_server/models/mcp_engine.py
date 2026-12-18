# -*- coding: utf-8 -*-
import ast
import json
import logging
import time

from odoo import models, _
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

SENSITIVE_FIELDS = {
    "password",
    "new_password",
    "totp_secret",
    "totp_counter",
    "api_key",
    "private_key",
    "oauth_uid",
    "signup_token",
    "password_crypt",
}


class MerkagoMcpEngine(models.AbstractModel):
    _name = "merkago.mcp.engine"
    _description = "MCP Tool Engine"

    def _icp(self, key, default=None):
        return self.env["ir.config_parameter"].sudo().get_param(key, default)

    # [Lolirine] Une case décochée dans les Paramètres supprime le paramètre système :
    # paramètre absent = case décochée. Les valeurs initiales (activé + Safe Mode)
    # sont posées à l'installation par data/mcp_scope_data.xml.
    def _is_enabled(self):
        return self._icp("merkago_mcp.enabled", "False") == "True"

    def _safe_mode(self, token=None):
        if token and token.safe_mode:
            return True
        return self._icp("merkago_mcp.safe_mode", "False") == "True"

    def _allow_write(self):
        return self._icp("merkago_mcp.allow_write", "False") == "True"

    def _allow_unlink(self):
        return self._icp("merkago_mcp.allow_unlink", "False") == "True"

    def _max_limit(self):
        try:
            return int(self._icp("merkago_mcp.max_limit", "200"))
        except ValueError:
            return 200

    def _default_limit(self):
        try:
            return int(self._icp("merkago_mcp.default_limit", "80"))
        except ValueError:
            return 80

    def _global_quota(self):
        try:
            return int(self._icp("merkago_mcp.daily_quota", "2000"))
        except ValueError:
            return 2000

    def _public_url(self):
        return (self._icp("merkago_mcp.public_base_url") or self._icp("web.base.url") or "").rstrip("/")

    def get_claude_connector_info(self):
        base = self._public_url()
        return {
            "sse_url": "%s/mcp/sse" % base if base else "/mcp/sse",
            "messages_url": "%s/mcp/messages" % base if base else "/mcp/messages",
            "health_url": "%s/mcp/health" % base if base else "/mcp/health",
            "instructions": _(
                "Claude Desktop → Settings → Connectors → Add custom connector.\n"
                "URL: %(sse)s\n"
                "Leave OAuth Client ID / Secret empty (Dynamic Registration).\n"
                "Claude opens Merkago login → sign in with your Odoo user → Allow.\n"
                "Optional legacy: Merkago MCP → Generate Token (Bearer)."
            )
            % {"sse": "%s/mcp/sse" % base if base else "/mcp/sse"},
        }

    def _user_env(self, token):
        return self.env(user=token.user_id.id)

    def _allowed_scopes(self, token):
        # [Lolirine] un token sans scope n'a accès à rien (avant : accès à TOUS les scopes)
        return token.sudo().scope_ids.filtered("active")

    def _get_scope(self, token, model_name):
        return self._allowed_scopes(token).filtered(lambda s: s.model_name == model_name)[:1]

    def _filter_fields(self, Model, fields_list):
        valid = []
        for fname in fields_list or []:
            if fname in SENSITIVE_FIELDS:
                continue
            if fname not in Model._fields:
                continue
            field = Model._fields[fname]
            if getattr(field, "groups", None) and "base.group_system" in (field.groups or ""):
                continue
            valid.append(fname)
        if not valid:
            # default public-ish fields
            for fname in ("id", "display_name", "name"):
                if fname in Model._fields:
                    valid.append(fname)
        return valid

    def _company_domain(self, token):
        companies = token.company_ids or token.user_id.company_ids
        if not companies:
            return []
        return ["|", ("company_id", "=", False), ("company_id", "in", companies.ids)]

    def _merge_domain(self, token, scope, domain, Model=None):
        domain = list(domain or [])
        extras = []
        if scope and scope.domain_force:
            try:
                extras.append(ast.literal_eval(scope.domain_force))
            except Exception as exc:
                raise UserError(_("Invalid scope domain: %s") % exc)
        # [Lolirine] filtre société uniquement si le modèle a un champ company_id
        # (sinon erreur "Invalid field company_id" sur ir.module.module, website…)
        company_dom = []
        if Model is None or "company_id" in Model._fields:
            company_dom = self._company_domain(token)
        parts = [domain] if domain else []
        parts.extend(extras)
        if company_dom:
            parts.append(company_dom)
        if not parts:
            return []
        return list(Domain.AND([Domain(p) for p in parts]))

    def _audit(self, token, tool_name, model_name, summary, ok=True, error=None, count=0, duration_ms=0, ip=None):
        if self._icp("merkago_mcp.audit_enabled", "False") != "True":
            return
        self.env["merkago.mcp.audit.log"].sudo().create(
            {
                "token_id": token.id,
                "user_id": token.user_id.id,
                "tool_name": tool_name,
                "model_name": model_name,
                "summary": summary,
                "ok": ok,
                "error": error,
                "result_count": count,
                "duration_ms": duration_ms,
                "ip": ip,
            }
        )

    def list_tools(self):
        return [
            {
                "name": "odoo_list_models",
                "description": "List Odoo models exposed to this MCP token (whitelist scopes).",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "odoo_describe_model",
                "description": "Describe fields of an Odoo model available to this token.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"model": {"type": "string"}},
                    "required": ["model"],
                },
            },
            {
                "name": "odoo_search_read",
                "description": "Search and read Odoo records. Domain is an Odoo domain list.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "model": {"type": "string"},
                        "domain": {"type": "array"},
                        "fields": {"type": "array", "items": {"type": "string"}},
                        "limit": {"type": "integer"},
                        "offset": {"type": "integer"},
                        "order": {"type": "string"},
                    },
                    "required": ["model"],
                },
            },
            {
                "name": "odoo_read",
                "description": "Read Odoo records by ids.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "model": {"type": "string"},
                        "ids": {"type": "array", "items": {"type": "integer"}},
                        "fields": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["model", "ids"],
                },
            },
            {
                "name": "odoo_create",
                "description": "Create an Odoo record (blocked in Safe Mode).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "model": {"type": "string"},
                        "values": {"type": "object"},
                    },
                    "required": ["model", "values"],
                },
            },
            {
                "name": "odoo_write",
                "description": "Write Odoo records (blocked in Safe Mode).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "model": {"type": "string"},
                        "ids": {"type": "array", "items": {"type": "integer"}},
                        "values": {"type": "object"},
                    },
                    "required": ["model", "ids", "values"],
                },
            },
            {
                "name": "odoo_company_context",
                "description": "Show current user and allowed companies for this token.",
                "inputSchema": {"type": "object", "properties": {}},
            },
            # [Lolirine] lettrage : deux outils volontairement etroits
            {
                "name": "odoo_reconcile_statement_line",
                "description": (
                    "Reconcile one unreconciled bank statement line with posted invoices, bills or "
                    "credit notes of a single partner (blocked in Safe Mode). The suspense line is "
                    "moved to the partner account and reconciled; any surplus stays as partner credit."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "statement_line_id": {"type": "integer"},
                        "move_ids": {"type": "array", "items": {"type": "integer"}},
                    },
                    "required": ["statement_line_id", "move_ids"],
                },
            },
            {
                "name": "odoo_reconcile_lines",
                "description": (
                    "Reconcile posted, unreconciled journal items that share the same receivable or "
                    "payable account and the same partner (blocked in Safe Mode)."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "line_ids": {"type": "array", "items": {"type": "integer"}},
                    },
                    "required": ["line_ids"],
                },
            },
        ]

    def call_tool(self, token, name, arguments=None, ip=None):
        arguments = arguments or {}
        if not self._is_enabled():
            raise UserError(_("MCP server is disabled."))
        if not token._check_quota(self._global_quota()):
            raise UserError(_("Daily MCP quota exceeded for this token."))
        start = time.time()
        try:
            result = self._dispatch(token, name, arguments)
            duration = int((time.time() - start) * 1000)
            token._bump_usage()
            count = 0
            if isinstance(result, list):
                count = len(result)
            elif isinstance(result, dict) and "records" in result:
                count = len(result.get("records") or [])
            self._audit(
                token,
                name,
                arguments.get("model"),
                json.dumps(arguments, default=str)[:1000],
                ok=True,
                count=count,
                duration_ms=duration,
                ip=ip,
            )
            return result
        except Exception as exc:
            duration = int((time.time() - start) * 1000)
            self._audit(
                token,
                name,
                arguments.get("model"),
                json.dumps(arguments, default=str)[:1000],
                ok=False,
                error=str(exc),
                duration_ms=duration,
                ip=ip,
            )
            raise

    def _dispatch(self, token, name, arguments):
        env = self._user_env(token)
        if name == "odoo_list_models":
            scopes = self._allowed_scopes(token)
            return [
                {
                    "model": s.model_name,
                    "name": s.name,
                    "perm_read": s.perm_read,
                    "perm_write": s.perm_write,
                    "perm_create": s.perm_create,
                    "perm_unlink": s.perm_unlink,
                    "pack": s.pack,
                }
                for s in scopes
            ]
        if name == "odoo_company_context":
            return {
                "user": token.user_id.login,
                "companies": token.company_ids.mapped("name")
                or token.user_id.company_ids.mapped("name"),
                "safe_mode": self._safe_mode(token),
                "allow_write": self._allow_write() and not self._safe_mode(token),
            }
        if name == "odoo_describe_model":
            model_name = arguments.get("model")
            scope = self._get_scope(token, model_name)
            if not scope or not scope.perm_read:
                raise AccessError(_("Model not allowed: %s") % model_name)
            Model = env[model_name]
            fields_info = []
            for fname, field in Model._fields.items():
                if fname in SENSITIVE_FIELDS:
                    continue
                fields_info.append(
                    {
                        "name": fname,
                        "type": field.type,
                        "string": field.string,
                        "required": bool(field.required),
                    }
                )
            return {"model": model_name, "fields": fields_info[:200]}
        if name == "odoo_search_read":
            return self._tool_search_read(env, token, arguments)
        if name == "odoo_read":
            return self._tool_read(env, token, arguments)
        if name == "odoo_create":
            return self._tool_create(env, token, arguments)
        if name == "odoo_write":
            return self._tool_write(env, token, arguments)
        if name == "odoo_reconcile_statement_line":
            return self._tool_reconcile_statement_line(env, token, arguments)
        if name == "odoo_reconcile_lines":
            return self._tool_reconcile_lines(env, token, arguments)
        raise UserError(_("Unknown tool: %s") % name)

    def _tool_search_read(self, env, token, arguments):
        model_name = arguments.get("model")
        scope = self._get_scope(token, model_name)
        if not scope or not scope.perm_read:
            raise AccessError(_("Read not allowed on %s") % model_name)
        Model = env[model_name]
        domain = self._merge_domain(token, scope, arguments.get("domain") or [], Model)
        limit = min(int(arguments.get("limit") or self._default_limit()), self._max_limit())
        offset = int(arguments.get("offset") or 0)
        order = arguments.get("order") or "id desc"
        fields_list = self._filter_fields(Model, arguments.get("fields"))
        records = Model.search_read(domain, fields_list, offset=offset, limit=limit, order=order)
        return {"records": records, "limit": limit, "offset": offset}

    def _tool_read(self, env, token, arguments):
        model_name = arguments.get("model")
        scope = self._get_scope(token, model_name)
        if not scope or not scope.perm_read:
            raise AccessError(_("Read not allowed on %s") % model_name)
        Model = env[model_name]
        ids = [int(i) for i in (arguments.get("ids") or [])][: self._max_limit()]
        fields_list = self._filter_fields(Model, arguments.get("fields"))
        # [Lolirine] le filtre du scope et des sociétés s'applique aussi à la lecture par id
        domain = self._merge_domain(token, scope, [("id", "in", ids)], Model)
        return {"records": Model.search_read(domain, fields_list)}

    def _ensure_write_allowed(self, token, scope, need_create=False):
        if self._safe_mode(token):
            raise UserError(_("Safe Mode is enabled — writes are blocked."))
        if not self._allow_write():
            raise UserError(_("Writes are disabled in MCP settings."))
        if need_create and (not scope or not scope.perm_create):
            raise AccessError(_("Create not allowed on this model."))
        if not need_create and (not scope or not scope.perm_write):
            raise AccessError(_("Write not allowed on this model."))

    def _sanitize_values(self, values):
        values = dict(values or {})
        for key in list(values):
            if key in SENSITIVE_FIELDS:
                values.pop(key, None)
        return values

    def _tool_create(self, env, token, arguments):
        model_name = arguments.get("model")
        scope = self._get_scope(token, model_name)
        self._ensure_write_allowed(token, scope, need_create=True)
        values = self._sanitize_values(arguments.get("values"))
        rec = env[model_name].create(values)
        return {"id": rec.id, "display_name": rec.display_name}

    def _tool_write(self, env, token, arguments):
        model_name = arguments.get("model")
        scope = self._get_scope(token, model_name)
        self._ensure_write_allowed(token, scope, need_create=False)
        values = self._sanitize_values(arguments.get("values"))
        ids = [int(i) for i in (arguments.get("ids") or [])]
        # [Lolirine] seuls les enregistrements visibles via le scope sont modifiables
        domain = self._merge_domain(token, scope, [("id", "in", ids)], env[model_name])
        recs = env[model_name].search(domain)
        recs.write(values)
        return {"updated": len(recs), "ids": recs.ids}

    # ------------------------------------------------------------------
    # [Lolirine] Lettrage. Deux outils etroits, soumis aux memes garde-fous que
    # l'ecriture : Safe Mode, "Allow Writes", scope account.move.line en ecriture,
    # et droits Odoo de l'utilisateur du token (aucun sudo).
    # ------------------------------------------------------------------
    _RECONCILE_ACCOUNT_TYPES = ("asset_receivable", "liability_payable")
    _RECONCILE_MOVE_TYPES = ("out_invoice", "out_refund", "in_invoice", "in_refund")

    def _reconcile_guard(self, token):
        scope = self._get_scope(token, "account.move.line")
        self._ensure_write_allowed(token, scope, need_create=False)

    def _reconcile_open_lines(self, moves):
        return moves.line_ids.filtered(
            lambda l: l.account_id.account_type in self._RECONCILE_ACCOUNT_TYPES and not l.reconciled
        )

    def _tool_reconcile_statement_line(self, env, token, arguments):
        self._reconcile_guard(token)
        for model_name in ("account.bank.statement.line", "account.move"):
            scope = self._get_scope(token, model_name)
            if not scope or not scope.perm_read:
                raise AccessError(_("Read not allowed on %s") % model_name)
        st = env["account.bank.statement.line"].browse(int(arguments.get("statement_line_id") or 0)).exists()
        move_ids = [int(i) for i in (arguments.get("move_ids") or [])][:20]
        moves = env["account.move"].browse(move_ids).exists()
        if not st or not moves or len(moves) != len(set(move_ids)):
            raise UserError(_("Statement line or invoice not found."))
        if any(m.state != "posted" or m.move_type not in self._RECONCILE_MOVE_TYPES for m in moves):
            raise UserError(_("Only posted invoices, bills and credit notes can be reconciled."))
        if any(m.company_id != st.company_id for m in moves):
            raise UserError(_("Statement line and invoices belong to different companies."))
        if len(moves.mapped("commercial_partner_id")) != 1:
            raise UserError(_("All invoices must belong to the same partner."))
        suspense = st.move_id.line_ids.filtered(lambda l: l.account_id == st.journal_id.suspense_account_id)
        if len(suspense) != 1:
            raise UserError(_("This statement line has no single suspense line (already reconciled?)."))
        lines = self._reconcile_open_lines(moves)
        if not lines:
            raise UserError(_("These invoices have nothing left to reconcile."))
        if len(lines.mapped("account_id")) != 1:
            raise UserError(_("The open invoice lines are on different accounts."))
        if sum(lines.mapped("amount_residual")) * suspense.balance >= 0:
            raise UserError(_("The payment direction does not match these invoices."))
        suspense.with_context(check_move_validity=False).write(
            {"account_id": lines[0].account_id.id, "partner_id": lines[0].partner_id.id}
        )
        (suspense + lines).reconcile()
        moves.invalidate_recordset()
        st.invalidate_recordset()
        return {
            "statement_line_id": st.id,
            "is_reconciled": st.is_reconciled,
            "remaining_credit": suspense.amount_residual,
            "moves": [
                {"id": m.id, "name": m.name, "payment_state": m.payment_state, "amount_residual": m.amount_residual}
                for m in moves
            ],
        }

    def _tool_reconcile_lines(self, env, token, arguments):
        self._reconcile_guard(token)
        line_ids = [int(i) for i in (arguments.get("line_ids") or [])][:40]
        lines = env["account.move.line"].browse(line_ids).exists()
        if len(lines) < 2 or len(lines) != len(set(line_ids)):
            raise UserError(_("At least two existing journal items are required."))
        if any(l.parent_state != "posted" or l.reconciled for l in lines):
            raise UserError(_("Journal items must be posted and not yet reconciled."))
        if len(lines.mapped("account_id")) != 1 or lines[0].account_id.account_type not in self._RECONCILE_ACCOUNT_TYPES:
            raise UserError(_("Journal items must share one receivable or payable account."))
        if len(lines.mapped("partner_id.commercial_partner_id")) != 1:
            raise UserError(_("Journal items must belong to the same partner."))
        if not (any(l.amount_residual > 0 for l in lines) and any(l.amount_residual < 0 for l in lines)):
            raise UserError(_("Both a debit and a credit are needed to reconcile."))
        lines.reconcile()
        lines.invalidate_recordset()
        return {
            "lines": [
                {"id": l.id, "move": l.move_name, "amount_residual": l.amount_residual, "reconciled": l.reconciled}
                for l in lines
            ]
        }
