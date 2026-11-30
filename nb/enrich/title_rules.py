"""Deterministic title classifier. Runs offline, is explainable, and is the fallback
when no Claude key is set.

Output: function, seniority, is_recruiter, is_hiring_manager_likely
"""
from __future__ import annotations

import re

FUNCTIONS = ["product", "eng", "data/ML", "design", "recruiting", "sales", "ops",
             "research", "founder", "student", "other"]
SENIORITIES = ["intern", "IC", "senior IC", "manager", "director", "VP+", "founder/C-level"]
SENIORITY_RANK = {s: i for i, s in enumerate(SENIORITIES)}


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


# ---------------------------------------------------------------- seniority
FOUNDER_RX = _rx(r"\b(co-?\s?founder|cofounder|founder)\b(?!'?s office|s'? office|’s office)")
C_LEVEL_RX = _rx(r"\b(ceo|cto|coo|cfo|cpo|cmo|cio|ciso|cro|cpto|ctpo|cco|chief (?!of staff)[a-z ]*officer|chief executive"
                 r"|chief technology|chief product|chief [a-z]+ officer|managing partner|founding partner|general partner)\b"
                 r"|(?<!vice )(?<!vice-)\bpresident\b|\bowner\b(?<!product owner)")
PRODUCT_OWNER_RX = _rx(r"product owner")
VP_RX = _rx(r"\b(vice president|vice-president|vp|svp|evp|sr\.? vp|managing director|executive director|"
            r"regional vice president|venture partner|global head|vice chancellor|provost)\b|^partner$|\band partner\b|, partner$")
PARTNER_NOT_SENIOR_RX = _rx(r"(talent|people|hr|business|sourcing|recruit\w*|compensation|acquisition|success|solutions?|channel|account)\s+partner")
AVP_RX = _rx(r"\bavp\b|assistant vice president")
DIRECTOR_RX = _rx(r"\bdirector\b|\bhead\b|\bdean\b|general manager|executive leader|\bprincipal \(director\)")
DIRECTOR_DOWNGRADE_RX = _rx(r"\bassistant director\b|\bdirector of first impressions\b")
MANAGER_RX = _rx(r"\bmanager\b|\bmgr\b|team lead(er)?\b|\bsupervisor\b|\bleader\b|\bforeman\b|chief of staff|\bmanaging\b")
# "manager" titles that are usually individual contributors
IC_MANAGER_RX = _rx(r"\b(product|program|project|account|marketing|community|campaign|category|delivery|customer success|success|"
                    r"relationship|portfolio|brand|content|social media|case|asset|property|territory|sales|business development|"
                    r"partner|partnerships?|solutions?|implementation|media|event|growth|channel|engagement|insights?|"
                    r"technical program|technical product|digital product|data product|scrum|release|vendor|crm|seo|"
                    r"store|shift|office|area sales|key account|national account)\s+manager")
STRONG_MANAGER_RX = _rx(r"\b(senior manager|sr\.? manager|group product manager|engineering manager|"
                        r"(?<!business )development manager|deputy manager|assistant manager|associate manager|general manager|"
                        r"lead manager)\b|^manager\b")
SENIOR_RX = _rx(r"\b(senior|sr\.?|snr|staff|principal|principle|lead|distinguished|architect|expert|specialist iii|"
                r"iii|iv|professor|lecturer|tech lead|senior associate|consultant ii)\b|\bsenior$|- senior")
MTS_RX = _rx(r"member of technical staff|technical staff$|special projects staff")
SENIOR_MTS_RX = _rx(r"(senior|sr\.?|principal|lead) member of technical staff")
INTERN_RX = _rx(r"\b(intern|interns|internship|trainee|apprentice|apprenticeship|co-?op|student|undergrad\w*|"
                r"teaching assistant|research assistant|graduate assistant|course assistant|grader|"
                r"fellow|fellowship|scholar|summer analyst|summer associate|phd|ph\.d|doctoral|"
                r"graduate engineer|graduate technologist|get|gat|pgt|studying|incoming .*intern|resident assistant|"
                r"ambassador|class representative|instructional student)\b")
INTERN_EXCEPT_RX = _rx(r"student attraction|students? (success|services|affairs)|visiting scholar|technical fellow|"
                       r"venture partner|executive-in-residence|lifetime member")

# ---------------------------------------------------------------- function
RECRUIT_RX = _rx(r"recruit|talent acquisition|talent partner|talent advisor|talent attraction|talent lead|"
                 r"technical talent|head of talent|emerging talent|early career|university relations|\bur\b|sourcer|"
                 r"sourcing partner|headhunt|executive search|placement|staffing|student attraction|^talent$|"
                 r"talent and people|talent management|campus recruit|\bta\b(?! ?\()")
HR_RX = _rx(r"\bhr\b|human resources|people (ops|operations|partner|experience|insights)|hrbp|compensation|payroll|benefits")
STUDENT_RX = _rx(r"\bstudent\b|undergrad|teaching assistant|\bta\b|grader|course (assistant|facilitator)|graduate assistant|"
                 r"class representative|studying|campus ambassador|student ambassador|instructional student|"
                 r"resident assistant|\bpgt\b|graduate student instructor")
RESEARCH_STRONG_RX = _rx(r"research (assistant|scholar|intern|associate|fellow|specialist|engineer|scientist)|graduate student researcher|"
                         r"\bphd\b|ph\.d|doctoral|postdoc|post-doc|visiting scholar|researcher\b")
DESIGN_EXCLUDE_RX = _rx(r"design (verification|engineer|for test)|(analog|physical|asic|\bic\b|rf|mechanical|electrical|circuit|chip|"
                        r"hardware|cad|structural|piping|hvac|module|computer aided)[\w &-]{0,20}design|\bdv engineer|bridge design|"
                        r"electrical designer|design \(|instructional design")
DESIGN_RX = _rx(r"designer|\bux\b|\bui\b|ui/ux|ux/ui|user experience|user research|ux research|product design|graphic|"
                r"visual design|creative (designer|director)|motion graphic|design lead|head of design|art director|"
                r"illustrat|interaction design|design (manager|director)|^design\b|experience and design")
MARKETING_RX = _rx(r"product marketing|marketing|market research|\bbrand\b|\bseo\b|\bsem\b|social media|public relations|"
                   r"\bpr\b|communications|advertis|demand gen|content (strategist|creator|marketing|writer)|copywrit|"
                   r"growth hack|influencer|marketer")
SALES_ENGINEER_RX = _rx(r"sales engineer|pre-?sales|solutions? specialist|solutions engineer|solution consultant|"
                        r"solutions consultant|account executive|\bsdr\b|\bbdr\b|business development|sales|"
                        r"account (manager|director|management)|key account|territory|insurance agent|"
                        r"relationship banker|inside sales|lead generation|revenue|\bgtm\b|go-to-market|"
                        r"partnerships?|alliances|channel|customer success|commercial excellence|evangelis|"
                        r"\bgrowth\b|brand representative|crm specialist|property (consultant|specialist)|partner success|\bcsm\b|"
                        r"account lead|global accounts|alliance")
PRODUCT_RX = _rx(r"\bproduct (manager|management|owner|lead|leader|director|head|strategy|operations|ops|builder|"
                 r"advisor|specialist|executive|innovation|enablement|and design|& design|& strategy|& program|"
                 r"& growth|@|activation|liaison|mangement|mangager)|(vp|vice president|director|head|lead|leader)[\w ,&-]{0,20}"
                 r"\bproducts?\b|\bpm\b|\bapm\b|chief product|\bcpo\b|"
                 r"\bproduct$|^product\b")
DATA_STRONG_RX = _rx(r"data scien|machine learning|\bml\b|\bai/ml\b|\baiml\b|deep learning|\bnlp\b|computer vision|mlops|"
                     r"data engineer|data analy|analytics|business intelligence|\bbi\b|data architect|big data|statistic|"
                     r"applied (research )?scientist|applied ai|genai|gen ai|generative ai|\bllm\b|data steward|"
                     r"bioinformatic|computational biolog|data (platform|product|specialist|associate|research|science|"
                     r"integration|co-op|compliance|services|intern|& ai|and ai|report)|quant(itative)? (analyst|research)|"
                     r"decision scien|forecast|ai engineer|artificial intelligence|\bai\b[\w /&-]{0,25}engineer|"
                     r"ai (research|specialist|consultant|scientist|lead|developer|evaluator|programmer|systems|enablement|"
                     r"architect|builder|governance|strategy|solutions|platform|delivery|portfolio)|reporting (analyst|developer)|"
                     r"\bdata\b analyst|report analyst|llm trainer|tableau|power bi|product analyst|\bai\b[\w &/-]{0,20}\blead\b|^ai lead")
ENG_RX = _rx(r"engineer|engineering|developer|\bsde\b|\bsdet\b|software|devops|devsecops|\bsre\b|site reliability|"
             r"programmer|architect|technical staff|full[- ]?stack|back[- ]?end|front[- ]?end|\bqa\b|quality assurance|"
             r"\btester\b|test (engineer|tech)|firmware|embedded|\bit\b|information technology|system admin|systems? "
             r"(analyst|specialist|administrator)|network|\bcloud\b|security|cyber|penetration|infrastructure|technician|"
             r"technologist|\bcoder\b|\bweb\b|mobile|\bios\b|android|odoo|salesforce (developer|admin)|automation|\brpa\b|"
             r"database|\bdba\b|help ?desk|tech lead|\bcto\b|\bcio\b|chief technology|chief information|"
             r"\bctf\b|mainframe|sharepoint|\bsap\b|\berp\b|technical (support|consultant|analyst|lead|manager|assistant)|"
             r"forward deploy|\bhardware\b|\bvlsi\b|\basic\b|electronics|metrology|\bcad\b|scrum master|\bmts\b|builder$|"
             r"enginner|\btechnology\b|\btechnical\b|mern|stack|system development|validation")
RESEARCH_RX = _rx(r"research|scientist|professor|lecturer|faculty|scholar|academic|\bdean\b|vice chancellor|provost|"
                  r"postdoc")
OPS_RX = _rx(r"operations|\bops\b|consult|analyst|finance|financial|accountant|accounting|audit|\btax\b|"
             r"program manag|project manag|\btpm\b|\bpmo\b|delivery|strateg|supply chain|procurement|purchas|buyer|"
             r"logistic|planner|planning|administrat|coordinator|assistant|clerk|legal|attorney|counsel|lawyer|"
             r"compliance|\brisk\b|invest|banker|trader|associate|executive|chief of staff|business architect|"
             r"change management|implementation|support|customer service|service|merchandis|estimator|surveyor|"
             r"quantity|actuar|underwrit|treasurer|controller|bookkeep|paralegal|\bmanager\b|\bmanagement\b|scheduler|"
             r"programs?\b|project|engagement|enablement|office|secretary|cashier|specialist|staff\b|\bmis\b")
CHIEF_FUNCTION = [
    (_rx(r"\bcto\b|\bcio\b|\bciso\b|chief (technology|technical|information|digital|data|ai|security)"), "eng"),
    (_rx(r"\bcpo\b|\bcpto\b|\bctpo\b|chief product"), "product"),
    (_rx(r"\bcmo\b|\bcro\b|chief (marketing|revenue|growth|commercial|partnerships)"), "sales"),
    (_rx(r"\bcfo\b|\bcoo\b|chief (financial|operating|people|investment|outcome|strategy)"), "ops"),
]


def classify_title(title: str | None) -> dict:
    t = (title or "").strip()
    if not t:
        return {"function": "other", "seniority": None, "is_recruiter": False,
                "is_hiring_manager_likely": False, "why": "empty title"}
    low = t.lower()
    # "Executive Assistant to X, CEO" describes the assistant, not the CEO
    m = re.search(r"\b(assistant|chief of staff|ea) to\b", low)
    if m:
        low = low[:m.start()] + m.group(1)
    low = re.sub(r"office of the (ceo|cto|cfo|coo|cpo|founder|president)s?", "office", low)

    # ---------- function
    function = None
    why = ""
    is_founder = bool(FOUNDER_RX.search(low)) and not re.search(r"founding (engineer|member|team|ai|product|technical|designer)", low)
    if re.search(r"board member|advisory board|board of advisors|board advisor|^member$|lifetime member|"
                 r"independent advis|^advisor$|^adviser$", low) and not is_founder and not C_LEVEL_RX.search(low):
        function, why = "other", "board, advisor, or member"
    elif is_founder:
        function, why = "founder", "founder keyword"
    elif RECRUIT_RX.search(low) and not re.search(r"career (advisor|coach|counsel)|placement coordinator|student counselor", low):
        function, why = "recruiting", "recruiting keyword"
    if function is None:
        for rx, fn in CHIEF_FUNCTION:
            if rx.search(low):
                function, why = fn, "C-level title"
                break
    if function is None and re.search(r"\b(ceo|chief executive|president|owner|businessman|proprietor)\b", low) \
            and not PRODUCT_OWNER_RX.search(low) and not re.search(r"vice[- ]president|co-president|club|council", low):
        function, why = "founder", "CEO or owner"
    if function is None and RESEARCH_STRONG_RX.search(low) and not DATA_STRONG_RX.search(low) \
            and not re.search(r"user research|ux research|experience research|research (analyst|& development|and development)|r&d", low):
        function, why = "research", "research role"
    if function is None and STUDENT_RX.search(low):
        function, why = "student", "student role"
    if function is None and DESIGN_RX.search(low) and not DESIGN_EXCLUDE_RX.search(low) and "product manag" not in low:
        function, why = "design", "design keyword"
    if function is None and MARKETING_RX.search(low) and not re.search(r"marketing (analytics|data|measurement|automation engineer)", low) \
            and not re.search(r"\bproduct manag", low):
        function, why = "sales", "marketing / go-to-market"
    if function is None and PRODUCT_RX.search(low) and not re.search(r"product (engineer|developer|analyst|designer|security|data analyst|support)", low) \
            and not re.search(r"^(busines+ )?/? ?product analyst", low):
        function, why = "product", "product keyword"
    if function is None and re.search(r"\b(technical )?(program|project) manag\w*|\btpm\b|\bpmo\b|scrum master", low) \
            and not re.search(r"\bproduct manag", low):
        function, why = "ops", "program or project management"
    if function is None and SALES_ENGINEER_RX.search(low):
        function, why = "sales", "sales keyword"
    if function is None and DATA_STRONG_RX.search(low):
        function, why = "data/ML", "data or ML keyword"
    if function is None and DESIGN_EXCLUDE_RX.search(low):
        function, why = "eng", "engineering design"
    if function is None and ENG_RX.search(low):
        function, why = "eng", "engineering keyword"
    if function is None and RESEARCH_RX.search(low):
        function, why = "research", "research or academic keyword"
    if function is None and HR_RX.search(low):
        function, why = "ops", "HR"
    if function is None and OPS_RX.search(low):
        function, why = "ops", "operations / business keyword"
    if function is None and re.search(r"\bai\b|applied science|\bml\b", low):
        function, why = "data/ML", "AI keyword"
    if function is None and re.search(r"\bintern\b|internship|trainee|co-?op\b|\bget\b|\bgat\b|apprentice", low):
        function, why = "student", "internship"
    if function is None:
        function, why = "other", "no rule matched"

    # ---------- seniority
    seniority = _seniority(low)

    is_recruiter = function == "recruiting"
    rank = SENIORITY_RANK.get(seniority or "IC", 1)
    is_hm = (not is_recruiter) and (
        (rank >= SENIORITY_RANK["manager"] and function in {"product", "eng", "data/ML", "design", "research", "founder"})
        or rank >= SENIORITY_RANK["director"]
    )
    return {"function": function, "seniority": seniority, "is_recruiter": bool(is_recruiter),
            "is_hiring_manager_likely": bool(is_hm), "why": why}


def _seniority(low: str) -> str:
    if (FOUNDER_RX.search(low) and not re.search(r"founding (engineer|member|team|ai|product|technical|designer)", low)) \
            or (C_LEVEL_RX.search(low) and not PRODUCT_OWNER_RX.search(low)
                and not re.search(r"vice[- ]president|co-president|chief of staff|club|council|chapter|society", low)):
        return "founder/C-level"
    if INTERN_RX.search(low) and not INTERN_EXCEPT_RX.search(low):
        # "Research Assistant Professor" style is rare; an intern word wins
        if not re.search(r"\b(professor|director|manager|head)\b", low) or re.search(r"\bintern\b|trainee", low):
            return "intern"
    if AVP_RX.search(low):
        return "director"
    if VP_RX.search(low) and not PARTNER_NOT_SENIOR_RX.search(low) and not re.search(r"\bpartner (manager|program)", low):
        if not re.search(r"vice president of (the )?(club|chapter)|executive vice president\b.*(fraternity|psi)", low):
            return "VP+"
    if DIRECTOR_RX.search(low) and not re.search(r"\bhead (graphic|chef|cook|coach|of household)", low):
        if DIRECTOR_DOWNGRADE_RX.search(low):
            return "manager"
        return "director"
    if MANAGER_RX.search(low):
        if STRONG_MANAGER_RX.search(low) or not IC_MANAGER_RX.search(low):
            return "manager"
        # an IC flavoured manager title, e.g. Product Manager
        return "senior IC" if SENIOR_RX.search(low) else "IC"
    if MTS_RX.search(low) and not SENIOR_MTS_RX.search(low):
        return "IC"
    if SENIOR_RX.search(low):
        return "senior IC"
    return "IC"
