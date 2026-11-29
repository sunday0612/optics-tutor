"""
mathfmt.py —— 把实验原理里的公式（LaTeX 的一个小子集）排成标准形式：
  Word 报告用 Office Math（OMML，Word 里可以直接双击编辑的公式），网页报告用 MathML。
只用 Python 标准库。

支持：\\frac{a}{b}  \\sqrt{x}  \\sqrt[n]{x}  x^{2}  x_{\\mathrm{min}}  \\left( ... \\right)  \\bar{x}
      \\sin \\cos \\tan \\cot \\arctan \\exp \\ln \\lg \\min \\max \\operatorname{erfc}
      \\text{中文}  \\mathrm{min}  希腊字母（\\lambda 或直接写 λ）  \\pm \\times \\cdot \\approx \\propto \\le \\ge \\partial ...
解析失败时抛出 MathError，调用方改用原来的纯文字。
"""
from xml.sax.saxutils import escape


class MathError(ValueError):
    pass


SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
    "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "ell": "ℓ", "hbar": "ℏ",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
OPS = {
    "pm": "±", "mp": "∓", "times": "×", "cdot": "·", "approx": "≈", "propto": "∝", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "to": "→", "infty": "∞", "partial": "∂", "parallel": "∥", "prime": "′", "circ": "°", "degree": "°",
    "lt": "<", "gt": ">", "sim": "∼", "equiv": "≡", "cdots": "⋯", "ldots": "…", "nabla": "∇", "perp": "⊥",
}
FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "exp", "ln", "lg", "log", "min", "max", "det"}
SPACES = {",": " ", ";": " ", ":": " ", "quad": " ", "qquad": "  ", " ": " ", "!": ""}
UPRIGHT_GREEK = set("ΓΔΘΛΞΠΣΦΨΩ")   # 大写希腊字母按国标用正体
MINUS = "−"


# ---------------------------------------------------------------- 词法 + 语法
def _tokens(s):
    i, n, out = 0, len(s), []
    while i < n:
        c = s[i]
        if c == "\\":
            j = i + 1
            if j < n and s[j].isascii() and s[j].isalpha():
                while j < n and s[j].isascii() and s[j].isalpha():
                    j += 1
                out.append(("cmd", s[i + 1:j]))
            elif j < n:
                j += 1
                out.append(("cmd", s[i + 1:j]))
            else:
                raise MathError("末尾多了反斜杠")
            i = j
        elif c.isspace():
            i += 1
        elif c.isdigit() or (c == "." and i + 1 < n and s[i + 1].isdigit()):
            j = i
            while j < n and (s[j].isdigit() or s[j] == "."):
                j += 1
            out.append(("num", s[i:j])); i = j
        elif c in "{}^_":
            out.append((c, c)); i += 1
        elif c == "'":
            out.append(("op", "′")); i += 1
        elif ord(c) >= 0x2E80:                       # 中文等：当正文处理
            j = i
            while j < n and ord(s[j]) >= 0x2E80:
                j += 1
            out.append(("cjk", s[i:j])); i = j
        elif c.isalpha():
            out.append(("id", c)); i += 1
        else:
            out.append(("op", MINUS if c == "-" else c)); i += 1
    return out


class _P:
    def __init__(self, s):
        self.s, self.t, self.i = s, _tokens(s), 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        if tok[0] is None:
            raise MathError("公式不完整")
        self.i += 1
        return tok

    def expect(self, kind):
        tok = self.take()
        if tok[0] != kind:
            raise MathError("缺少 %s" % kind)

    def raw_group(self):
        """\\text{...}、\\mathrm{...} 的内容：原样读到配对的右花括号"""
        self.expect("{")
        depth, parts = 1, []
        while True:
            k, v = self.take()
            if k == "{":
                depth += 1
            elif k == "}":
                depth -= 1
                if depth == 0:
                    break
            parts.append(("\\" + v) if k == "cmd" else (v if k != "op" or v != MINUS else "-"))
        return "".join(parts)

    def group(self):
        k, _ = self.peek()
        if k == "{":
            self.take()
            items = self.seq(stop="}")
            self.expect("}")
            return items
        return [self.atom()]

    def seq(self, stop=None):
        items = []
        while True:
            k, v = self.peek()
            if k is None or k == stop or (k == "cmd" and v == "right"):
                return items
            items.append(self.scripted())

    def scripted(self):
        base = self.atom()
        sub = sup = None
        while self.peek()[0] in ("^", "_") or self.peek() == ("op", "′"):
            if self.peek() == ("op", "′"):           # θ_1' 排成 θ 右上角的撇、右下角的 1
                self.take()
                sup = (sup or []) + [("op", "′")]
                continue
            k, _ = self.take()
            arg = self.group()
            if k == "^":
                if sup is not None and any(t != ("op", "′") for t in sup):
                    raise MathError("上标重复")
                sup = (sup or []) + arg
            else:
                if sub is not None:
                    raise MathError("下标重复")
                sub = arg
        if sub is None and sup is None:
            return base
        return ("script", base, sub, sup)

    def atom(self):
        k, v = self.take()
        if k == "id":
            return ("id", v)
        if k == "num":
            return ("num", v)
        if k == "op":
            return ("op", v)
        if k == "cjk":
            return ("text", v)
        if k == "{":
            items = self.seq(stop="}")
            self.expect("}")
            return ("row", items)
        if k == "cmd":
            if v in ("frac", "dfrac", "tfrac"):
                return ("frac", self.group(), self.group())
            if v == "sqrt":
                idx = None
                if self.peek() == ("op", "["):
                    self.take()
                    idx = []
                    while self.peek() != ("op", "]"):
                        if self.peek()[0] is None:
                            raise MathError("根指数缺少 ]")
                        idx.append(self.scripted())
                    self.take()
                return ("sqrt", self.group(), idx)
            if v == "left":
                o = self.take()
                items = self.seq()
                k2, v2 = self.take()
                if (k2, v2) != ("cmd", "right"):
                    raise MathError("\\left 没有配对的 \\right")
                c = self.take()
                return ("fence", self._delim(o), self._delim(c), items)
            if v in ("text", "mbox"):
                return ("text", self.raw_group())
            if v == "operatorname":
                return ("fn", self.raw_group())
            if v in ("mathrm", "rm"):
                return ("rm", self.raw_group())
            if v in ("bar", "overline"):
                return ("bar", self.group())
            if v == "hat":
                return ("acc", "^", self.group())
            if v in FUNCS:
                return ("fn", v)
            if v in SYMBOLS:
                return ("id", SYMBOLS[v])
            if v in OPS:
                return ("op", OPS[v])
            if v in SPACES:
                return ("sp", SPACES[v])
            if v in ("{", "}", "|", "%", "#", "&", "_"):
                return ("op", v)
            raise MathError("不认识的命令 \\%s" % v)
        raise MathError("多余的 %s" % v)

    @staticmethod
    def _delim(tok):
        k, v = tok
        if k == "op":
            return "" if v == "." else v
        if k == "cmd":
            return {"{": "{", "}": "}", "|": "‖", "langle": "⟨", "rangle": "⟩", "lvert": "|", "rvert": "|"}.get(v, "")
        raise MathError("括号写错")


def parse(tex):
    p = _P(str(tex))
    items = p.seq()
    if p.peek()[0] is not None:
        raise MathError("括号不配对")
    if not items:
        raise MathError("空公式")
    return items


# ---------------------------------------------------------------- MathML（网页）
def _tall(items):
    """含分式、根号的才需要可伸缩的大括号；平的内容用普通括号，避免伸缩字形两侧多出空隙"""
    for x in items:
        k = x[0]
        if k in ("frac", "sqrt"):
            return True
        if k == "row" and _tall(x[1]):
            return True
        if k == "fence" and _tall(x[3]):
            return True
        if k in ("bar", "acc") and _tall(x[-1]):
            return True
        if k == "script" and (_tall([x[1]]) or _tall(x[2] or []) or _tall(x[3] or [])):
            return True
    return False


def _is_fn(x):
    return x[0] == "fn" or (x[0] == "script" and x[1][0] == "fn")


def _gap_after(items, i):
    """函数名（sin、ln 等）后面跟的不是括号时，留一个细空格，和 LaTeX 的排法一致"""
    if not _is_fn(items[i]) or i + 1 >= len(items):
        return False
    nx = items[i + 1]
    return not ((nx[0] == "op" and nx[1] in "([,=)]") or (nx[0] == "fence" and nx[1] in "([") or nx[0] == "sp")


def _gap_before(items, i):
    """d sinφ、2 arctan…：函数名前面紧跟变量或数字时也留细空格"""
    if i == 0 or not _is_fn(items[i]):
        return False
    pv = items[i - 1]
    return pv[0] in ("id", "num", "script", "frac", "sqrt", "bar", "acc", "fence", "row") or (pv[0] == "op" and pv[1] in ")]′")


def _gap(items, i):
    return _gap_after(items, i) or _gap_before(items, i + 1) if i + 1 < len(items) else False


def _ml(items):
    return "".join(_ml1(x) + ('<mspace width="0.1667em"/>' if _gap(items, i) else "") for i, x in enumerate(items))


def _row(items):
    return items[0] if len(items) == 1 else ("row", items)


def _ml1(x):
    k = x[0]
    if k == "id":
        v = x[1]
        return '<mi mathvariant="normal">%s</mi>' % escape(v) if v in UPRIGHT_GREEK else "<mi>%s</mi>" % escape(v)
    if k == "num":
        return "<mn>%s</mn>" % escape(x[1])
    if k == "op":
        v = x[1]
        if v in "([":
            return '<mo stretchy="false">%s</mo>' % escape(v)
        if v in ")]":
            return '<mo stretchy="false">%s</mo>' % escape(v)
        return "<mo>%s</mo>" % escape(v)
    if k == "sp":
        return '<mspace width="0.25em"/>' if x[1] else ""
    if k == "text":
        return "<mtext>%s</mtext>" % escape(x[1])
    if k in ("rm", "fn"):
        return '<mi mathvariant="normal">%s</mi>' % escape(x[1])
    if k == "row":
        return "<mrow>%s</mrow>" % _ml(x[1])
    if k == "frac":
        return "<mfrac><mrow>%s</mrow><mrow>%s</mrow></mfrac>" % (_ml(x[1]), _ml(x[2]))
    if k == "sqrt":
        if x[2]:
            return "<mroot><mrow>%s</mrow><mrow>%s</mrow></mroot>" % (_ml(x[1]), _ml(x[2]))
        return "<msqrt>%s</msqrt>" % _ml(x[1])
    if k == "fence" and not _tall(x[3]):
        return "<mrow>%s%s%s</mrow>" % ('<mo stretchy="false">%s</mo>' % escape(x[1]) if x[1] else "", _ml(x[3]),
                                        '<mo stretchy="false">%s</mo>' % escape(x[2]) if x[2] else "")
    if k == "fence":
        o = '<mo fence="true" lspace="0" rspace="0">%s</mo>' % escape(x[1]) if x[1] else ""
        c = '<mo fence="true" lspace="0" rspace="0">%s</mo>' % escape(x[2]) if x[2] else ""
        return "<mrow>%s%s%s</mrow>" % (o, _ml(x[3]), c)
    if k == "bar":
        return '<mover accent="true"><mrow>%s</mrow><mo>‾</mo></mover>' % _ml(x[1])
    if k == "acc":
        return '<mover accent="true"><mrow>%s</mrow><mo>%s</mo></mover>' % (_ml(x[2]), escape(x[1]))
    if k == "script":
        base, sub, sup = x[1], x[2], x[3]
        b = "<mrow>%s</mrow>" % _ml1(base)
        if sub is not None and sup is not None:
            return "<msubsup>%s<mrow>%s</mrow><mrow>%s</mrow></msubsup>" % (b, _ml(sub), _ml(sup))
        if sub is not None:
            return "<msub>%s<mrow>%s</mrow></msub>" % (b, _ml(sub))
        return "<msup>%s<mrow>%s</mrow></msup>" % (b, _ml(sup))
    raise MathError(k)


def to_mathml(tex, display=False):
    return '<math xmlns="http://www.w3.org/1998/Math/MathML"%s>%s</math>' % (
        ' display="block"' if display else "", _ml(parse(tex)))


# ---------------------------------------------------------------- OMML（Word）
FONT = '<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" w:eastAsia="宋体"/></w:rPr>'


def _mr(text, upright=False, normal=False):
    if text == "":
        return ""
    pr = "<m:rPr><m:nor/></m:rPr>" if normal else ('<m:rPr><m:sty m:val="p"/></m:rPr>' if upright else "")
    return '<m:r>%s%s<m:t xml:space="preserve">%s</m:t></m:r>' % (pr, FONT, escape(text))


def _om(items):
    return "".join(_om1(x) + (_mr("\u2009", upright=True) if _gap(items, i) else "") for i, x in enumerate(items))


def _om1(x):
    k = x[0]
    if k == "id":
        return _mr(x[1], upright=x[1] in UPRIGHT_GREEK)
    if k in ("num", "op"):
        return _mr(x[1], upright=True)
    if k == "sp":
        return _mr(x[1], upright=True)
    if k == "text":
        return _mr(x[1], normal=True)
    if k in ("rm", "fn"):
        return _mr(x[1], upright=True)
    if k == "row":
        return _om(x[1])
    if k == "frac":
        return "<m:f><m:num>%s</m:num><m:den>%s</m:den></m:f>" % (_om(x[1]), _om(x[2]))
    if k == "sqrt":
        if x[2]:
            return "<m:rad><m:deg>%s</m:deg><m:e>%s</m:e></m:rad>" % (_om(x[2]), _om(x[1]))
        return '<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>%s</m:e></m:rad>' % _om(x[1])
    if k == "fence" and not _tall(x[3]):
        return _mr(x[1], upright=True) + _om(x[3]) + _mr(x[2], upright=True)
    if k == "fence":
        return '<m:d><m:dPr><m:begChr m:val="%s"/><m:endChr m:val="%s"/></m:dPr><m:e>%s</m:e></m:d>' % (
            escape(x[1], {'"': "&quot;"}), escape(x[2], {'"': "&quot;"}), _om(x[3]))
    if k == "bar":
        return '<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>%s</m:e></m:bar>' % _om(x[1])
    if k == "acc":
        return '<m:acc><m:accPr><m:chr m:val="%s"/></m:accPr><m:e>%s</m:e></m:acc>' % (escape(x[1]), _om(x[2]))
    if k == "script":
        base, sub, sup = x[1], x[2], x[3]
        e = "<m:e>%s</m:e>" % _om1(base)
        if sub is not None and sup is not None:
            return "<m:sSubSup>%s<m:sub>%s</m:sub><m:sup>%s</m:sup></m:sSubSup>" % (e, _om(sub), _om(sup))
        if sub is not None:
            return "<m:sSub>%s<m:sub>%s</m:sub></m:sSub>" % (e, _om(sub))
        return "<m:sSup>%s<m:sup>%s</m:sup></m:sSup>" % (e, _om(sup))
    raise MathError(k)


def to_omml(tex):
    """行内公式：可以直接放进 <w:p> 里，夹在 <w:r> 之间"""
    return "<m:oMath>%s</m:oMath>" % _om(parse(tex))


def to_omml_para(tex):
    """独立公式：整段居中"""
    return '<w:p><w:pPr><w:spacing w:before="60" w:after="60"/></w:pPr><m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>%s</m:oMathPara></w:p>' % to_omml(tex)
