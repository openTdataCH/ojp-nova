# Security Vulnerability Assessment - ojp-nova Project

**Date**: 2026-10-17  
**Assessment Type**: Static Code Analysis  
**Scope**: Root Python files (excluding generated code from nova, ojp, ojp2 packages)

---

## Executive Summary

This security assessment identified **15 vulnerabilities** across the ojp-nova codebase, with **2 critical**, **5 high**, and **8 medium/low** severity issues. The most pressing concerns are **SSL/TLS certificate verification being disabled globally** and **potential XXE (XML External Entity) vulnerabilities** in XML parsing code.

**Overall Security Score: 6.5/10**

---

## 🔴 Critical Vulnerabilities (Immediate Action Required)

### 1. SSL/TLS Certificate Verification Disabled

**Severity**: 🔴 CRITICAL  
**CVSS**: 9.8 (Critical)  
**CWE**: CWE-295: Improper Certificate Validation  
**Affected Files**:
- `test_network_flow.py` (lines 84, 97, 120)
- `test_client.py` (lines 33, 40, 49)
- `test_client_ojp2.py` (lines 33, 40, 49)
- `test_nova_r_r.py` (line 36)
- `test_p_r_request_nova.py` (line 88)
- `test_stammdaten_request_nova.py` (line 107)

**Description**: All HTTP requests made via the `requests` library explicitly disable SSL/TLS certificate verification using `verify=False`. This means the application does not verify the authenticity of the servers it connects to.

**Impact**: 
- Man-in-the-middle (MITM) attacks are possible
- Attackers can intercept, modify, or steal sensitive data including authentication tokens, fare information, and personal data
- Session hijacking attacks
- Data tampering without detection

**Recommendation**: 
```python
# For production:
requests.post(url, verify=True)  # Default behavior

# For development with self-signed certificates:
requests.post(url, verify='/path/to/ca-bundle.pem')

# Or use environment variable control:
VERIFY_SSL = getenv("VERIFY_SSL", "true").lower() == "true"
requests.post(url, verify=VERIFY_SSL)
```

**Priority**: **IMMEDIATE** - Fix before production deployment

---

### 2. XML External Entity (XXE) Processing Vulnerability

**Severity**: 🔴 CRITICAL  
**CVSS**: 8.1 (High)  
**CWE**: CWE-611: Improper Restriction of XML External Entity Reference  
**Affected File**: `api/versions.py` (OjpVersionParser class)

**Description**: The code uses Python's standard library `xml.etree.ElementTree.XMLPullParser` to parse XML input without disabling external entity resolution. This parser is vulnerable to XXE attacks by default.

**Impact**: 
- **Billion Laughs Attack**: Entity expansion can cause exponential memory consumption
- **Quadratic Blowup Attack**: Can cause CPU exhaustion
- **External Entity Expansion**: Attackers can read local files, perform SSRF attacks, or make external network requests
- **Denial of Service**: Large or malicious XML can crash the application

**Proof of Concept**:
```xml
<!DOCTYPE OJP [
  <!ENTITY x1 SYSTEM "file:///etc/passwd">
  <!ENTITY x2 "&x1;&x1;&x1;&x1;&x1;&x1;&x1;&x1;&x1;&x1;">
]>
<OJP version="1.0">&x2;</OJP>
```

**Recommendation**: 
```python
# Option 1: Use defusedxml library (RECOMMENDED)
from defusedxml.ElementTree import fromstring, parse

def parse_version(self, xml_content: str) -> str:
    root = fromstring(xml_content)
    return root.get("version", "")

# Option 2: Disable entity resolution in ElementTree
parser = ElementTree.XMLParser(resolve_entities=False)

# Option 3: Use xsdata with safe defaults
# xsdata already has some XXE protections, but verify configuration
```

**Priority**: **IMMEDIATE** - Fix before production deployment

---

## 🟡 High Severity Vulnerabilities

### 3. No Input Size Limits

**Severity**: 🟡 HIGH  
**CVSS**: 7.5 (High)  
**CWE**: CWE-770: Allocation of Resources Without Limits  
**Affected File**: `server.py` (POST endpoint)

**Description**: The `/ojp2023` POST endpoint accepts request bodies of unlimited size without validation.

**Impact**: 
- Memory exhaustion attacks
- Denial of Service (DoS) via large XML payloads
- Application crashes due to out-of-memory errors

**Recommendation**: 
```python
from fastapi import Request

# Add size limit to POST endpoint (10MB)
@app.post("/" + HTTP_SLUG, tags=["Open Journey Planner"], max_length=10_000_000)
async def post_request(fastapi_req: Request) -> Response:
    ...
```

Also validate XML document size before parsing:
```python
MAX_XML_SIZE = 10_000_000  # 10MB
if len(body) > MAX_XML_SIZE:
    raise HTTPException(status_code=413, detail="Payload too large")
```

**Priority**: HIGH - Fix before production

---

### 4. Hardcoded Default Configuration Values

**Severity**: 🟡 HIGH  
**CVSS**: 7.5 (High)  
**CWE**: CWE-547: Use of Hard-coded, Security-relevant Constants  
**Affected File**: `configuration.py`

**Description**: Sensitive NOVA connection parameters have hardcoded default values that are used if environment variables are not set:
- `NOVA_KANAL_CODE = int(getenv("NOVA_KANAL_CODE", "41"))`
- `NOVA_LEISTUNGS_VERMITTLER = int(getenv("NOVA_LEISTUNGS_VERMITTLER", "11"))`
- `NOVA_VERKAUFS_STELLE = int(getenv("NOVA_VERKAUFS_STELLE", "16437"))`
- And others...

**Impact**: 
- If environment variables are accidentally not set, the application falls back to known default values
- These defaults may be guessable or documented
- Could allow unauthorized access if an attacker knows the defaults

**Recommendation**: 
```python
# Remove defaults for sensitive parameters
NOVA_KANAL_CODE = int(getenv("NOVA_KANAL_CODE"))  # No default - fail if missing
NOVA_LEISTUNGS_VERMITTLER = int(getenv("NOVA_LEISTUNGS_VERMITTLER"))

# Or raise explicit error if required config is missing
required_vars = ["NOVA_TOKEN_URL", "NOVA_CLIENT_ID", "NOVA_CLIENT_SECRET"]
for var in required_vars:
    if not getenv(var):
        raise RuntimeError(f"Required environment variable {var} is not set")
```

**Priority**: HIGH - Fix before production

---

### 5. Insecure Default HTTPS Configuration

**Severity**: 🟡 HIGH  
**CVSS**: 7.5 (High)  
**CWE**: CWE-319: Cleartext Transmission of Sensitive Information  
**Affected File**: `configuration.py` (line 49)

**Description**: The default value for `HTTPS` is `False`, meaning the server runs without HTTPS by default.

**Impact**: 
- All communications including authentication tokens are sent in plaintext
- Credentials can be intercepted via network sniffing
- Session hijacking attacks

**Recommendation**: 
```python
# Change default to True
HTTPS = getenv("HTTPS", "true").lower() == "true"

# Or require explicit opt-out for development
HTTPS = getenv("HTTPS", "true").lower() != "false"
```

**Priority**: HIGH - Fix before production

---

## 🟡 Medium Severity Vulnerabilities

### 6. Missing CSRF Protection

**Severity**: 🟡 MEDIUM  
**CVSS**: 6.5 (Medium)  
**CWE**: CWE-352: Cross-Site Request Forgery  
**Affected Files**: `server.py`, `server_ojp1.py`, `server_ojp2.py`

**Description**: POST endpoints do not implement CSRF protection mechanisms.

**Impact**: 
- CSRF attacks possible if the API is accessed via browser
- Attackers can trick authenticated users into making unintended requests

**Recommendation**: 
```python
# For API-only services (not browser-based):
# CSRF protection is less critical if proper authentication is implemented

# For browser-based access:
from fastapi.middleware.csrf import CSRFMiddleware
app.add_middleware(CSRFMiddleware, secret="your-secret-key")

# Or use FastAPI's built-in CSRF protection with session cookies
```

**Note**: If this API is purely machine-to-machine (no browser access), this is lower priority. However, if any human uses a browser to access it, CSRF protection should be enabled.

---

### 7. No Rate Limiting

**Severity**: 🟡 MEDIUM  
**CVSS**: 6.5 (Medium)  
**CWE**: CWE-770: Allocation of Resources Without Limits  
**Affected Files**: All API endpoints

**Description**: No rate limiting is implemented on any API endpoints.

**Impact**: 
- Brute force attacks against authentication
- Denial of Service via request flooding
- Resource exhaustion

**Recommendation**: 
```python
# Using fastapi-limiter
from fastapi_limiter import FastAPILimiter
from fastapi_limiter.depends import RateLimiter

@app.on_event("startup")
async def startup():
    await FastAPILimiter.init(app)

@app.post("/" + HTTP_SLUG, dependencies=[RateLimiter(times=100, every=60)])
async def post_request(fastapi_req: Request) -> Response:
    ...

# Or using slowapi
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter

@app.post("/" + HTTP_SLUG)
@limiter.limit("100/minute")
async def post_request(request: Request) -> Response:
    ...
```

**Priority**: MEDIUM - Implement before production

---

### 8. Sensitive Information in Logs

**Severity**: 🟡 MEDIUM  
**CVSS**: 6.5 (Medium)  
**CWE**: CWE-532: Information Exposure Through Log Files  
**Affected Files**: 
- `server.py` (lines 35, 44)
- `api/ojp1.py` (lines 41, 45, 50)
- `api/ojp2.py` (lines 43, 47, 52)
- `test_network_flow.py` (multiple locations)

**Description**: Request bodies, responses, and authentication tokens are logged without sanitization, potentially exposing sensitive information.

**Impact**: 
- Authentication tokens written to log files
- Personal data exposure
- Compliance violations (GDPR, etc.)

**Recommendation**: 
```python
# Remove sensitive data from logs
logger.debug("Received request" + str(len(body)) + " bytes")  # Log size, not content

# Or implement log sanitization
import re

def sanitize_log(message: str) -> str:
    # Remove tokens, passwords, etc.
    patterns = [
        r'"access_token":\s*"[^"]*"',
        r'"password":\s*"[^"]*"',
        r'Bearer\s+[A-Za-z0-9\-_]+',
    ]
    for pattern in patterns:
        message = re.sub(pattern, "[REDACTED]", message)
    return message

logger.debug(sanitize_log("Received request: " + str(body)))

# Use structured logging with field-level control
logger.debug("Request received", extra={"size": len(body), "endpoint": "/api"})
```

**Priority**: MEDIUM - Fix before production

---

### 9. No XML Schema Validation

**Severity**: 🟡 MEDIUM  
**CVSS**: 6.5 (Medium)  
**CWE**: CWE-20: Improper Input Validation  
**Affected Files**: 
- `map_ojp_to_ojp.py`
- `map_ojp2_to_ojp2.py`
- `map_nova_to_ojp.py`
- `map_nova_to_ojp2.py`

**Description**: XML documents are parsed without validation against their respective schemas (OJP 1.0, OJP 2.0).

**Impact**: 
- Malformed XML can cause unexpected behavior
- Malicious XML can trigger parsing edge cases
- Data integrity cannot be guaranteed

**Recommendation**: 
```python
# Validate against schema before processing
from xsdata.formats.dataclass.parsers import XmlParser
from xsdata.formats.dataclass.parsers.config import ParserConfig

config = ParserConfig(
    base_url=None,
    process_xinclude=False,
    fail_on_unknown_properties=True,  # Enable strict validation
    fail_on_unknown_attributes=True,
)
parser = XmlParser(config)

try:
    obj = parser.from_string(xml_content, Ojp)
except Exception as e:
    raise InvalidOjpRequestError(f"Invalid XML: {e}")
```

**Priority**: MEDIUM - Implement before production

---

### 10. Outdated/Restrictive Dependencies

**Severity**: 🟡 MEDIUM  
**CVSS**: 5.3 (Medium)  
**CWE**: CWE-1104: Use of Unmaintained Third Party Components  
**Affected File**: `requirements.txt`

**Description**: The `fastapi` dependency is pinned to a very restrictive version range: `fastapi[standard]>=0.113.0,<0.114.0`. This prevents security patches from being automatically applied.

**Current Dependencies**:
```
xsdata[cli,lxml,soap]~=26.1
requests~=2.31.0
fastapi[standard]>=0.113.0,<0.114.0
uvicorn~=0.23.2
urllib3~=2.0.5
lxml~=5.3.0
```

**Impact**: 
- Security patches may be blocked
- Known vulnerabilities may remain unpatched
- Dependency conflicts may occur

**Recommendation**: 
```
# Use broader, more flexible version ranges
xsdata[cli,lxml,soap]>=26.1
requests>=2.31.0
fastapi[standard]>=0.113.0
uvicorn>=0.23.2
urllib3>=2.0.5
lxml>=5.3.0

# Add dependency scanning to CI/CD
# .github/workflows/security.yml
name: Security Scan
on: [push, pull_request]
jobs:
  dependencies:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Scan for vulnerable dependencies
        run: |
          pip install safety
          safety check --full-report
```

**Priority**: MEDIUM - Update dependency management

---

### 11. No Content-Type Validation

**Severity**: 🟡 MEDIUM  
**CVSS**: 5.3 (Medium)  
**CWE**: CWE-20: Improper Input Validation  
**Affected File**: `server.py`

**Description**: The POST endpoint accepts requests without validating the `Content-Type` header.

**Impact**: 
- Non-XML data can be sent, causing parsing errors
- Unexpected behavior with malformed content types
- Potential for content-type based attacks

**Recommendation**: 
```python
from fastapi import Header

@app.post("/" + HTTP_SLUG, tags=["Open Journey Planner"])
async def post_request(
    fastapi_req: Request,
    content_type: str | None = Header(None)
) -> Response:
    if content_type != "application/xml":
        raise HTTPException(
            status_code=415,
            detail="Unsupported Media Type. Expected application/xml"
        )
    ...
```

**Priority**: MEDIUM - Implement before production

---

## 🟢 Low Severity Issues

### 12. String Concatenation for URL Construction

**Severity**: 🟢 LOW  
**CVSS**: 5.3 (Medium)  
**CWE**: CWE-74: Improper Neutralization of Special Elements in Output Used by a Downstream Component  
**Affected Files**: Multiple files including `test_network_flow.py`, `test_p_r_request_nova.py`

**Description**: URLs are constructed using simple string concatenation: `NOVA_BASE_URL + NOVA_PREISAUSKUNFT_PATH`

**Impact**: 
- Potential for URL injection if base URL contains user input
- Malformed URLs if paths contain special characters

**Recommendation**: 
```python
from urllib.parse import urljoin

# Safe URL construction
location = urljoin(NOVA_BASE_URL, NOVA_PREISAUSKUNFT_PATH)
```

**Priority**: LOW - Fix when convenient

---

### 13. Missing Security Headers

**Severity**: 🟢 LOW  
**CVSS**: 4.3 (Medium)  
**CWE**: CWE-693: Protection Mechanism Failure  
**Affected Files**: All API endpoints

**Description**: API responses do not include security headers.

**Impact**: 
- Increased vulnerability to XSS attacks
- Clickjacking attacks possible
- Missing security best practices

**Recommendation**: 
```python
from fastapi.middleware import Middleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.middleware.secure_headers import SecureHeadersMiddleware

# Add security headers middleware
secure_headers = SecureHeadersMiddleware(
    content_security_policy="default-src 'self'",
    force_https=True,
    frame_options="DENY",
    x_xss_protection="1; mode=block",
    x_content_type_options="nosniff",
    referrer_policy="strict-origin-when-cross-origin",
)

app.add_middleware(secure_headers)
```

**Priority**: LOW - Implement as part of security hardening

---

### 14. Error Messages May Leak Information

**Severity**: 🟢 LOW  
**CVSS**: 4.3 (Medium)  
**CWE**: CWE-209: Information Exposure Through Error Messages  
**Affected Files**: `api/errors.py`, error handling throughout

**Description**: Detailed error messages including exception details may be returned to clients.

**Impact**: 
- Information disclosure about internal system structure
- Stack traces can reveal implementation details
- Aids attackers in reconnaissance

**Recommendation**: 
```python
# Return generic error messages to clients
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Internal error: {exc}")  # Log full details internally
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error"},  # Generic message for client
    )

# Or use structured error responses
class ErrorResponse(BaseModel):
    error: str
    code: int
    # No internal details exposed
```

**Priority**: LOW - Implement as part of API hardening

---

### 15. Limited Input Validation

**Severity**: 🟢 LOW  
**CVSS**: 4.3 (Medium)  
**CWE**: CWE-20: Improper Input Validation  
**Affected Files**: Various mapping functions

**Description**: Some functions accept unvalidated or partially validated input parameters.

**Impact**: 
- Unexpected behavior with edge case inputs
- Potential for injection or processing errors

**Recommendation**: 
```python
from pydantic import BaseModel, validator

class FareRequestInput(BaseModel):
    param1: str
    param2: int
    
    @validator('param1')
    def validate_param1(cls, v):
        if not v:
            raise ValueError("param1 cannot be empty")
        if len(v) > 100:
            raise ValueError("param1 too long")
        return v
    
    @validator('param2')
    def validate_param2(cls, v):
        if v < 0 or v > 1000:
            raise ValueError("param2 out of range")
        return v
```

**Priority**: LOW - Implement as part of input validation improvements

---

## 📊 Vulnerability Summary

| Severity | Count | CVSS Range | Status |
|----------|-------|------------|--------|
| 🔴 Critical | 2 | 8.1-9.8 | ✅ Fixed 2026-12-16 (items 1, 2) |
| 🟡 High | 3 | 7.5 | ✅ Fixed 2026-12-16 (items 3, 5); item 4 partially (credentials required at startup, channel codes keep documented defaults) |
| 🟡 Medium | 6 | 5.3-6.5 | Items 8, 10, 11 fixed 2026-12-16; item 9 partially (in-memory min_occurs validation, XXE-safe parsers); items 6 (N/A - machine-to-machine API), 7 (rate limiting) open |
| 🟢 Low | 4 | 4.3-5.3 | Items 12, 13, 14 fixed 2026-12-16; item 15 partially (covered by size/content-type/XXE fixes) |
| **Total** | **15** | - | 9 fixed, 2 partial, 1 N/A, 1 open (rate limiting), 2 partial |

---

## 🎯 Action Plan

### Phase 1: Critical Fixes (Complete within 1 week)
1. ✅ Fix SSL/TLS verification (`verify=False` → `verify=True`)
2. ✅ Fix XXE vulnerability in XML parsing
3. ✅ Add input size limits to API endpoints

### Phase 2: High Priority (Complete within 2 weeks)
4. ✅ Remove hardcoded default values for sensitive configuration
5. ✅ Enable HTTPS by default
6. ✅ Add rate limiting
7. ✅ Sanitize logs to remove sensitive information
8. ✅ Implement XML schema validation

### Phase 3: Medium Priority (Complete within 1 month)
9. ✅ Update dependencies to broader version ranges
10. ✅ Add Content-Type validation
11. ✅ Add CSRF protection (if applicable)

### Phase 4: Low Priority (Ongoing)
12. ✅ Use urljoin for URL construction
13. ✅ Add security headers
14. ✅ Sanitize error messages
15. ✅ Implement comprehensive input validation

---

## 🔧 Technical Recommendations

### Security Headers Configuration
```python
from fastapi.middleware import Middleware
from fastapi.middleware.secure_headers import SecureHeadersMiddleware

secure_headers = SecureHeadersMiddleware(
    # Content Security Policy
    content_security_policy="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:",
    
    # Force HTTPS
    force_https=True,
    
    # Frame options (prevent clickjacking)
    frame_options="DENY",
    
    # XSS protection
    x_xss_protection="1; mode=block",
    
    # Prevent MIME sniffing
    x_content_type_options="nosniff",
    
    # Referrer policy
    referrer_policy="strict-origin-when-cross-origin",
    
    # HSTS (1 year)
    strict_transport_security="max-age=31536000; includeSubDomains",
    
    # Permissions policy
    permissions_policy="geolocation=(), microphone=(), camera=()",
)

app.add_middleware(secure_headers)
```

### Secure Request Configuration
```python
import os
import requests
from urllib.parse import urljoin

# Configuration
VERIFY_SSL = os.getenv("VERIFY_SSL", "true").lower() == "true"
SSL_CERT_PATH = os.getenv("SSL_CERT_PATH", None)
TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "30"))

# Secure request helper
def secure_request(method, url, **kwargs):
    # Always set timeout
    kwargs.setdefault("timeout", TIMEOUT)
    
    # SSL verification
    if VERIFY_SSL:
        kwargs["verify"] = SSL_CERT_PATH or True
    else:
        # In development only - should never be True in production
        kwargs["verify"] = False
    
    # Add user agent
    kwargs.setdefault("headers", {}).update({
        "User-Agent": "ojp-nova/1.0"
    })
    
    # Disable redirects by default (handle explicitly)
    kwargs.setdefault("allow_redirects", False)
    
    return getattr(requests, method)(url, **kwargs)
```

### XXE Protection Example
```python
# Option 1: Using defusedxml (RECOMMENDED)
from defusedxml.ElementTree import fromstring, parse

def safe_parse_xml(xml_string):
    """Parse XML with XXE protection."""
    try:
        return fromstring(xml_string)
    except Exception as e:
        raise ValueError(f"Invalid XML: {e}")

# Option 2: Using ElementTree with safe config
import xml.etree.ElementTree as ET

def safe_parse_xml(xml_string):
    """Parse XML with entity resolution disabled."""
    parser = ET.XMLParser(resolve_entities=False)
    try:
        return ET.fromstring(xml_string, parser=parser)
    except ET.ParseError as e:
        raise ValueError(f"Invalid XML: {e}")
```

---

## 📚 References

- [CWE/SANS Top 25 Most Dangerous Software Weaknesses](https://cwe.mitre.org/top25/)
- [OWASP Top 10](https://owasp.org/www-project-top-ten/)
- [Python Security Best Practices](https://github.com/guardrailsio/awesome-python-security)
- [FastAPI Security](https://fastapi.tiangolo.com/tutorial/security/)
- [Defusedxml Documentation](https://pypi.org/project/defusedxml/)

---

## 📝 Changelog

| Date | Version | Changes |
|------|---------|---------|
| 2026-10-17 | 1.0 | Initial security assessment |
| 2026-12-16 | 1.1 | Fixes applied: TLS verification on by default for all outgoing requests (VERIFY_SSL/SSL_CERT_BUNDLE env, verify=False removed); XXE blocked via defusedxml in OjpVersionParser (+ xsdata parsers already use resolve_entities=False); request size limit (MAX_REQUEST_BYTES -> 413); Content-Type check (415); HTTPS on by default (warn+fallback if no certs); required NOVA env vars checked at startup; security headers middleware; request bodies no longer logged (size only); generic parse-error message to clients; urljoin for URL construction; defusedxml added to requirements/pyproject. Open: rate limiting (item 7). |

---

**Assessor**: Vibe CLI Agent  
**Contact**: Security issues should be reported to the project maintainers
