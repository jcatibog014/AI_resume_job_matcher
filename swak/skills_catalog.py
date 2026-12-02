"""The skills catalog: what code knows about skills, so it can match the sure things for free.

Each row is:  Canonical name | other names | family | category

- **Other names** (aliases) are the same skill: "JS" is JavaScript, "Postgres"
  is PostgreSQL, "MS Excel" is Excel. Matching an alias is an exact match.
- **Family** groups skills that are close but not the same: PostgreSQL and
  MySQL are both "SQL databases", Tableau and Power BI are both "BI tools".
  Code calls two skills of one family RELATED (half the points, match.py);
  Claude may also judge a skill related when the catalog doesn't know it.

A skill that isn't in the catalog still works: its name is cleaned
(`key()`) and compared as it is. The catalog only makes matching better.
It is also what practice mode (llm.FakeClaude) uses to find skills without Claude.
"""
import re
from functools import lru_cache

ROWS = """
SQL | structured query language, sql queries, t-sql, pl/sql | sql | hard
PostgreSQL | postgres, psql | sql-db | tool
MySQL | mariadb | sql-db | tool
SQL Server | mssql, microsoft sql server, ms sql | sql-db | tool
Oracle Database | oracle db, oracle | sql-db | tool
SQLite |  | sql-db | tool
MongoDB | mongo | nosql-db | tool
Redis |  | nosql-db | tool
Firebase | firestore | nosql-db | tool
BigQuery | google bigquery | warehouse | tool
Snowflake |  | warehouse | tool
Amazon Redshift | redshift | warehouse | tool
Databricks |  | warehouse | tool
dbt | data build tool | data-pipeline | tool
Airflow | apache airflow | data-pipeline | tool
ETL | elt, data pipelines, data pipeline | data-pipeline | hard
Spark | apache spark, pyspark | big-data | tool
Hadoop |  | big-data | tool
Kafka | apache kafka | big-data | tool
Python | python 3, python3 | programming | hard
R | r programming, rstudio | stats-programming | hard
pandas |  | python-data | tool
NumPy | numpy | python-data | tool
scikit-learn | sklearn, scikit learn | ml | tool
TensorFlow | tensorflow | deep-learning | tool
PyTorch | pytorch | deep-learning | tool
Machine Learning | ml, machine-learning | ml | hard
Deep Learning |  | deep-learning | hard
Natural Language Processing | nlp | ml | hard
Computer Vision |  | deep-learning | hard
Large Language Models | llm, llms, generative ai, genai, prompt engineering | ml | hard
Statistics | statistical analysis, statistical methods, inferential statistics | statistics | hard
A/B Testing | ab testing, a/b tests, split testing, experimentation | statistics | hard
Data Analysis | data analytics, analytics, analysing data, analyzing data | analysis | hard
Data Visualization | data visualisation, dashboards, dashboard, dashboarding, reporting dashboards | bi | hard
Data Cleaning | data wrangling, data cleansing, data preparation | analysis | hard
Data Modeling | data modelling, dimensional modeling | data-modeling | hard
Excel | microsoft excel, ms excel, spreadsheets, spreadsheet | spreadsheet | tool
Google Sheets | gsheets, google spreadsheets | spreadsheet | tool
Pivot Tables | pivot table, pivottables | spreadsheet | hard
VLOOKUP | xlookup, vlookup/xlookup, index match | spreadsheet | hard
Power BI | powerbi, microsoft power bi, power bi desktop | bi | tool
Tableau | tableau desktop | bi | tool
Looker | looker studio, google data studio, data studio | bi | tool
Qlik | qlikview, qlik sense | bi | tool
Metabase |  | bi | tool
DAX |  | bi | hard
Power Query | m language | bi | tool
JavaScript | js, javascript es6, es6, ecmascript | programming | hard
TypeScript | ts | programming | hard
Java |  | programming | hard
C# | c sharp, csharp | programming | hard
C++ | cpp | programming | hard
C |  | programming | hard
Go | golang | programming | hard
PHP |  | programming | hard
Ruby |  | programming | hard
Kotlin |  | mobile | hard
Swift |  | mobile | hard
Dart |  | mobile | hard
HTML | html5 | web | hard
CSS | css3 | web | hard
Sass | scss | web | tool
Tailwind CSS | tailwind | web | tool
Bootstrap |  | web | tool
React | react.js, reactjs | frontend | tool
Vue | vue.js, vuejs | frontend | tool
Angular | angularjs | frontend | tool
Next.js | nextjs | frontend | tool
Node.js | node, nodejs | backend | tool
Express | express.js, expressjs | backend | tool
Django |  | backend | tool
Flask |  | backend | tool
FastAPI |  | backend | tool
Laravel |  | backend | tool
Spring Boot | spring, spring framework | backend | tool
.NET | dotnet, asp.net, .net core | backend | tool
Ruby on Rails | rails | backend | tool
REST APIs | rest, rest api, restful apis, restful api, api development, apis | backend | hard
GraphQL |  | backend | hard
Flutter |  | mobile | tool
React Native |  | mobile | tool
Android Development | android | mobile | hard
iOS Development | ios | mobile | hard
Git | github, gitlab, bitbucket, version control | version-control | tool
Docker | containers, containerization | devops | tool
Kubernetes | k8s | devops | tool
CI/CD | ci cd, continuous integration, github actions, jenkins | devops | hard
Linux | unix, bash, shell scripting | devops | hard
AWS | amazon web services, ec2, s3, aws lambda | cloud | tool
Google Cloud | gcp, google cloud platform | cloud | tool
Microsoft Azure | azure | cloud | tool
Terraform | infrastructure as code | devops | tool
Unit Testing | automated testing, pytest, jest, unit tests, test automation | testing | hard
Manual Testing | qa testing, quality assurance, software testing | testing | hard
Selenium | cypress, playwright | testing | tool
Agile | agile methodology, scrum, kanban, sprints | project-method | hard
Jira | atlassian jira | project-tools | tool
Confluence |  | project-tools | tool
Trello | asana, monday.com, clickup | project-tools | tool
Project Management | project managing, managing projects | project-management | hard
PMP | project management professional | project-management | certification
Figma |  | design-tools | tool
Adobe Photoshop | photoshop | design-tools | tool
Adobe Illustrator | illustrator | design-tools | tool
Adobe InDesign | indesign | design-tools | tool
Adobe Premiere Pro | premiere pro, premiere | video | tool
After Effects | adobe after effects | video | tool
Canva |  | design-tools | tool
UI Design | user interface design, ui | ux | hard
UX Design | user experience, ux, ux research, user research | ux | hard
Wireframing | wireframes, prototyping, prototypes | ux | hard
Graphic Design |  | design | hard
Video Editing | video production | video | hard
Copywriting | copy writing, ad copy | writing | hard
Content Writing | content creation, blogging, article writing | writing | hard
Technical Writing | documentation | writing | hard
Editing | proofreading, copy editing | writing | hard
SEO | search engine optimization, search engine optimisation | seo | hard
SEM | search engine marketing, google ads, ppc, pay per click | paid-ads | hard
Meta Ads | facebook ads, instagram ads, meta ads manager, facebook ads manager | paid-ads | tool
Social Media Marketing | social media management, social media, smm, community management | social | hard
Email Marketing | email campaigns, mailchimp, klaviyo | email-marketing | hard
Google Analytics | ga4, google analytics 4 | web-analytics | tool
Digital Marketing | online marketing | marketing | hard
Content Strategy | content planning, content calendar | marketing | hard
Brand Management | branding | marketing | hard
Market Research | market analysis, competitor analysis | marketing | hard
HubSpot |  | crm | tool
Salesforce | sfdc | crm | tool
CRM | customer relationship management, crm software | crm | hard
Zendesk | freshdesk | helpdesk | tool
Customer Service | customer support, client support, customer care, customer satisfaction | customer-service | hard
Technical Support | tech support, it support, helpdesk support, troubleshooting | it-support | hard
Call Center | bpo, contact center, inbound calls, outbound calls | customer-service | domain
Sales | selling, b2b sales, b2c sales, inside sales | sales | hard
Lead Generation | prospecting, cold calling, cold emailing | sales | hard
Account Management | key account management, client management | sales | hard
Negotiation | negotiating | sales | soft
Accounting | bookkeeping, general ledger, accounts payable, accounts receivable | accounting | hard
Financial Analysis | financial modeling, financial modelling, financial reporting, fp&a | finance | hard
Budgeting | budget management, forecasting | finance | hard
Auditing | audit, internal audit | accounting | hard
Taxation | tax, tax filing, bir filing | accounting | hard
QuickBooks | xero | accounting-software | tool
SAP |  | erp | tool
Payroll | payroll processing | hr | hard
Recruitment | recruiting, talent acquisition, sourcing, hiring | hr | hard
Onboarding |  | hr | hard
Employee Relations | labor relations | hr | hard
Human Resources | hr, hr management, people operations | hr | domain
Administrative Support | admin support, office administration, clerical work, data entry | admin | hard
Virtual Assistance | virtual assistant, va | admin | hard
Scheduling | calendar management | admin | hard
Microsoft Office | ms office, office 365, microsoft 365 | office | tool
Microsoft Word | ms word, word | office | tool
PowerPoint | microsoft powerpoint, ms powerpoint, presentations deck, slides | office | tool
Google Workspace | g suite, gsuite, google docs | office | tool
Supply Chain | supply chain management, scm | logistics | domain
Logistics | warehousing, inventory management, inventory | logistics | domain
Procurement | purchasing, sourcing suppliers | logistics | hard
Operations Management | operations | operations | hard
Process Improvement | lean, six sigma, continuous improvement | operations | hard
Six Sigma Green Belt | lean six sigma green belt | operations | certification
Banking | banking operations | finance-domain | domain
Fintech | payments, digital payments, e-wallets | finance-domain | domain
E-commerce | ecommerce, online selling, shopify, lazada, shopee | ecommerce | domain
Retail |  | retail | domain
Healthcare | hospital, clinical | health | domain
Nursing | registered nurse, rn | health | hard
Teaching | tutoring, instruction, lesson planning | education | hard
Cybersecurity | information security, infosec, security | security | hard
Networking | computer networking, ccna, tcp/ip, network administration | it | hard
System Administration | sysadmin, windows server, active directory | it | hard
Communication | communication skills, verbal communication, written communication, communicating | communication | soft
Presentation Skills | presenting, public speaking, presentations | communication | soft
Stakeholder Management | stakeholder engagement, working with stakeholders | communication | soft
Teamwork | collaboration, team player, working in teams, cross-functional collaboration | teamwork | soft
Leadership | team leadership, leading teams, people management, team lead, managing a team | leadership | soft
Mentoring | coaching, training others | leadership | soft
Problem Solving | problem-solving, analytical thinking, critical thinking | thinking | soft
Attention to Detail | detail-oriented, detail oriented, accuracy | thinking | soft
Time Management | prioritization, prioritisation, meeting deadlines, organization skills | self-management | soft
Adaptability | flexibility, fast learner, quick learner | self-management | soft
Customer Focus | client focus, customer obsession | customer-service | soft
English | english language, fluent english, english proficiency | language | language
Filipino | tagalog | language | language
Japanese | nihongo | language | language
Mandarin | chinese, mandarin chinese | language | language
Korean |  | language | language
Spanish |  | language | language
Google Data Analytics Certificate | google data analytics professional certificate | data-cert | certification
AWS Certified Cloud Practitioner | aws cloud practitioner | cloud-cert | certification
AWS Solutions Architect | aws certified solutions architect | cloud-cert | certification
CPA | certified public accountant | accounting | certification
"""


def key(name):
    """A skill name for comparing: lowercase, single spaces, no dots or dashes at the ends."""
    text = (name or "").lower().replace("’", "'").replace("–", "-")
    text = re.sub(r"[\s_]+", " ", text).strip(" .,;:-()")
    return text


@lru_cache(maxsize=1)
def _tables():
    canonical, families, categories, aliases = {}, {}, {}, {}
    for row in ROWS.strip().splitlines():
        name, others, family, category = (part.strip() for part in row.split("|"))
        canonical[key(name)] = name
        families[name] = family
        categories[name] = category
        aliases[key(name)] = name
        for other in filter(None, (o.strip() for o in others.split(","))):
            aliases.setdefault(key(other), name)
    return canonical, families, categories, aliases


def canonical(name):
    """'postgres' -> 'PostgreSQL'. A skill the catalog doesn't know keeps its own (cleaned) name."""
    _, _, _, aliases = _tables()
    found = aliases.get(key(name))
    if found:
        return found
    # "SQL (PostgreSQL)" or "Excel skills": try without the words in brackets and a trailing "skills".
    trimmed = key(re.sub(r"\(.*?\)", "", name or ""))
    trimmed = re.sub(r" (skills?|knowledge|experience|proficiency)$", "", trimmed)
    return aliases.get(trimmed) or " ".join((name or "").split())


def known(name):
    return key(canonical(name)) in _tables()[0]


def family(name):
    return _tables()[1].get(canonical(name))


def category(name):
    return _tables()[2].get(canonical(name))


def same(a, b):
    return key(canonical(a)) == key(canonical(b))


def related(a, b):
    """Two different skills of one family: PostgreSQL and MySQL, Tableau and Power BI."""
    fa, fb = family(a), family(b)
    return bool(fa) and fa == fb and not same(a, b)


@lru_cache(maxsize=1)
def _finder():
    """One regular expression that finds every catalog name and alias in a line of text."""
    _, _, _, aliases = _tables()
    # Longest first, so "Power BI" wins over "BI" and "Microsoft Excel" over "Excel".
    names = sorted((a for a in aliases if len(a) > 1 or a in ("r", "c")), key=len, reverse=True)
    ambiguous = {"r", "c", "go", "word", "rest", "sales", "slides", "security", "operations", "audit", "tax",
                 "inventory", "payments", "retail", "ui", "ux", "va", "hr", "seo", "ml", "ts", "js", "node",
                 "spring", "rails", "express", "presenting", "accuracy", "flexibility", "forecasting", "lean",
                 "documentation", "editing", "branding", "tutoring", "hiring", "sourcing", "coaching", "instruction",
                 "collaboration", "prioritization", "selling", "purchasing", "testing", "android", "ios", "illustrator",
                 "premiere", "unix", "bash", "audit", "clinical", "hospital", "containers", "apis", "rest api"}
    pattern = "|".join(re.escape(n) for n in names if n not in ambiguous)
    return re.compile(rf"(?<![\w+#.-])({pattern})(?![\w+#-])", re.I)


def find_in(text):
    """[(canonical name, the words as written)] for every catalog skill named in this text."""
    _, _, _, aliases = _tables()
    found = []
    for match in _finder().finditer(text or ""):
        name = aliases.get(key(match.group(1)))
        if name and name not in (n for n, _ in found):
            found.append((name, match.group(1)))
    return found
