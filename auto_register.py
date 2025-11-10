#!/usr/bin/env python3
"""
Opinion.trade 自动化注册脚本
使用私钥自动完成注册流程
"""
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from faker import Faker
from hexbytes import HexBytes
from requests import exceptions as req_exc

from eth_account import Account
from eth_account.messages import encode_defunct

from web3 import Web3



PK_FILE_DEFAULT = Path("pk.txt")
DB_PATH_DEFAULT = Path("registrations.db")
DEFAULT_INVITE_CODE = ""
DEFAULT_INTRODUCTION = ""
DEFAULT_AVATAR_URL = ""
DEFAULT_REFERRAL_CODE = ""
HTTP_PROXY = (
    os.environ.get("OPINION_HTTP_PROXY")
    or os.environ.get("HTTP_PROXY")
    or os.environ.get("http_proxy")
)
HTTPS_PROXY = (
    os.environ.get("OPINION_HTTPS_PROXY")
    or os.environ.get("HTTPS_PROXY")
    or os.environ.get("https_proxy")
)
PROXIES: Dict[str, str] = {}
if HTTP_PROXY:
    PROXIES["http"] = HTTP_PROXY
if HTTPS_PROXY:
    PROXIES["https"] = HTTPS_PROXY

SESSION = requests.Session()
if PROXIES:
    SESSION.proxies.update(PROXIES)
if os.environ.get("OPINION_PROXY_TRUST_ENV", "0") != "1":
    SESSION.trust_env = False


def http_request(method: str, url: str, **kwargs):
    timeout = kwargs.pop("timeout", 10)
    return SESSION.request(method=method, url=url, timeout=timeout, **kwargs)


def http_get(url: str, **kwargs):
    return http_request("GET", url, **kwargs)


def http_post(url: str, **kwargs):
    return http_request("POST", url, **kwargs)


def http_put(url: str, **kwargs):
    return http_request("PUT", url, **kwargs)


def init_database(db_path: Path) -> None:
    db_path = db_path.expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                private_key TEXT NOT NULL,
                wallet_address TEXT NOT NULL UNIQUE,
                proxy_address TEXT,
                token TEXT,
                username TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def save_registration(
    db_path: Path,
    private_key: str,
    wallet_address: str,
    proxy_address: Optional[str],
    token: Optional[str],
    username: Optional[str]
) -> None:
    db_path = db_path.expanduser().resolve()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO registrations (private_key, wallet_address, proxy_address, token, username)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(wallet_address) DO UPDATE SET
                private_key=excluded.private_key,
                proxy_address=excluded.proxy_address,
                token=excluded.token,
                username=excluded.username,
                created_at=CURRENT_TIMESTAMP
            """,
            (private_key, wallet_address, proxy_address, token, username),
        )
        conn.commit()


def load_private_keys_from_txt(pk_file: Path) -> List[str]:
    pk_file = pk_file.expanduser()
    if not pk_file.exists():
        raise FileNotFoundError(f"未找到私钥文件: {pk_file}")

    with pk_file.open("r", encoding="utf-8") as f:
        lines = [line.strip() for line in f.readlines()]

    keys = [line for line in lines if line and not line.startswith("#")]
    keys = [k if k.startswith("0x") else f"0x{k}" for k in keys]

    if not keys:
        raise ValueError("未从私钥文件中解析到任何有效私钥。")

    return keys

ERC20_ABI = [
    {
        "constant": True,
        "inputs": [
            {"name": "owner", "type": "address"},
            {"name": "spender", "type": "address"}
        ],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "constant": True,
        "inputs": [],
        "name": "decimals",
        "outputs": [{"name": "", "type": "uint8"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "constant": False,
        "inputs": [
            {"name": "spender", "type": "address"},
            {"name": "value", "type": "uint256"}
        ],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "nonpayable",
        "type": "function"
    },
]

ERC1155_ABI = [
    {
        "constant": True,
        "inputs": [
            {"name": "account", "type": "address"},
            {"name": "operator", "type": "address"}
        ],
        "name": "isApprovedForAll",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "constant": False,
        "inputs": [
            {"name": "operator", "type": "address"},
            {"name": "approved", "type": "bool"}
        ],
        "name": "setApprovalForAll",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    },
]

MULTISEND_ABI = [
    {
        "inputs": [
            {"internalType": "bytes", "name": "transactions", "type": "bytes"}
        ],
        "name": "multiSend",
        "outputs": [],
        "stateMutability": "payable",
        "type": "function"
    }
]

SAFE_ABI = [
    {
        "inputs": [],
        "name": "nonce",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [
            {"internalType": "address", "name": "to", "type": "address"},
            {"internalType": "uint256", "name": "value", "type": "uint256"},
            {"internalType": "bytes", "name": "data", "type": "bytes"},
            {"internalType": "uint8", "name": "operation", "type": "uint8"},
            {"internalType": "uint256", "name": "safeTxGas", "type": "uint256"},
            {"internalType": "uint256", "name": "baseGas", "type": "uint256"},
            {"internalType": "uint256", "name": "gasPrice", "type": "uint256"},
            {"internalType": "address", "name": "gasToken", "type": "address"},
            {"internalType": "address", "name": "refundReceiver", "type": "address"},
            {"internalType": "uint256", "name": "_nonce", "type": "uint256"}
        ],
        "name": "getTransactionHash",
        "outputs": [{"internalType": "bytes32", "name": "", "type": "bytes32"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [
            {"internalType": "address", "name": "to", "type": "address"},
            {"internalType": "uint256", "name": "value", "type": "uint256"},
            {"internalType": "bytes", "name": "data", "type": "bytes"},
            {"internalType": "uint8", "name": "operation", "type": "uint8"},
            {"internalType": "uint256", "name": "safeTxGas", "type": "uint256"},
            {"internalType": "uint256", "name": "baseGas", "type": "uint256"},
            {"internalType": "uint256", "name": "gasPrice", "type": "uint256"},
            {"internalType": "address", "name": "gasToken", "type": "address"},
            {"internalType": "address", "name": "refundReceiver", "type": "address"},
            {"internalType": "bytes", "name": "signatures", "type": "bytes"}
        ],
        "name": "execTransaction",
        "outputs": [{"internalType": "bool", "name": "success", "type": "bool"}],
        "stateMutability": "payable",
        "type": "function"
    }
]

REFERRAL_CONTRACT_ABI = [
    {
        "inputs": [
            {"internalType": "address", "name": "trader", "type": "address"}
        ],
        "name": "getTraderReferralStatus",
        "outputs": [
            {
                "components": [
                    {"internalType": "address", "name": "referrer", "type": "address"},
                    {"internalType": "uint256", "name": "activatedAt", "type": "uint256"}
                ],
                "internalType": "struct TraderReferralInfo",
                "name": "info",
                "type": "tuple"
            },
            {"internalType": "bool", "name": "isDiscountActive", "type": "bool"},
            {"internalType": "uint256", "name": "remainingDiscountTime", "type": "uint256"}
        ],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [
            {
                "components": [
                    {"internalType": "address", "name": "trader", "type": "address"},
                    {"internalType": "address", "name": "referrer", "type": "address"},
                    {"internalType": "uint256", "name": "deadline", "type": "uint256"},
                    {"internalType": "bytes", "name": "signature", "type": "bytes"}
                ],
                "internalType": "struct TraderReferralBindingSignature",
                "name": "auth",
                "type": "tuple"
            }
        ],
        "name": "bindToReferrer",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    }
]

class OpinionRegister:
    DEFAULT_BASE_URL = "https://proxy.opinion.trade:8443"
    DEFAULT_RPC_URL = "https://bsc-dataseed.binance.org"
    DEFAULT_CHAIN_ID = 56
    ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"
    CHAIN_SETTINGS: Dict[int, Dict[str, Any]] = {
        56: {
            "exchange": "0x5F45344126D6488025B0b84A3A8189F2487a7246",
            "usdt": "0x55d398326f99059fF775485246999027B3197955",
            "conditional_tokens": "0xAD1a38cEc043e70E83a3eC30443dB285ED10D774",
            "multisend": "0x998739BFdAAdde7C933B942a68053933098f9EDa",
            "referral_contract": "0x1b4922496994f2840e2886Cf600C70eB66B25236",
            "min_allowance_units": 1_000_000_000,
            "target_allowance_multiplier": 2,
            "safe_tx_gas": 600_000,
            "exec_transaction_gas_limit": 800_000,
            "post_deploy_poll_attempts": 6,
            "post_deploy_poll_interval": 5,
        },
    }

    def __init__(
        self,
        private_key: str,
        base_url: str = DEFAULT_BASE_URL,
        rpc_url: str = DEFAULT_RPC_URL,
        chain_id: int = DEFAULT_CHAIN_ID
    ):
        """
        初始化注册客户端
        
        Args:
            private_key: 私钥（hex格式，带或不带0x前缀）
            base_url: API基础URL
        """
        # 移除0x前缀（如果有）
        if private_key.startswith('0x'):
            private_key = private_key[2:]
        
        self.account = Account.from_key(private_key)
        self.base_url = base_url.rstrip('/')
        self.wallet_address = self.account.address
        self.token: Optional[str] = None
        self.rpc_url = rpc_url.rstrip('/')
        self.chain_id = chain_id
        self._web3: Optional["Web3"] = None
        self.faker = Faker()

    @staticmethod
    def _print_http_error(action: str, error: req_exc.HTTPError) -> None:
        response = error.response
        status = response.status_code if response else "未知"
        if response is None:
            print(f"✗ {action} HTTP错误: 无响应对象，错误信息: {error}")
            return

        content_type = response.headers.get("Content-Type", "")
        try:
            if "application/json" in content_type.lower():
                body = json.dumps(response.json(), ensure_ascii=False)
            else:
                body = response.text
        except Exception:
            body = response.text

        preview = body if len(body) <= 800 else body[:800] + "...(截断)"
        print(f"✗ {action} HTTP错误: 状态码 {status}，响应内容: {preview}")

    @property
    def web3(self):
        if Web3 is None:
            raise RuntimeError("未安装 web3 库，请执行 `pip install web3` 后重试。")

        if self._web3 is None:
            request_kwargs = {"timeout": 20}
            if PROXIES:
                request_kwargs["proxies"] = PROXIES
            provider = Web3.HTTPProvider(self.rpc_url, request_kwargs=request_kwargs)
            self._web3 = Web3(provider)
            if not self._web3.is_connected():
                raise ConnectionError(f"无法连接到 RPC 节点: {self.rpc_url}")
        return self._web3

    def _get_chain_settings(self) -> Dict[str, Any]:
        settings = self.CHAIN_SETTINGS.get(self.chain_id)
        if not settings:
            raise ValueError(f"暂不支持链ID {self.chain_id}")
        return settings

    def _to_checksum(self, address: str) -> str:
        return self.web3.to_checksum_address(address)

    def _get_contract(self, address: str, abi: List[Dict[str, Any]]):
        return self.web3.eth.contract(self._to_checksum(address), abi=abi)

    @staticmethod
    def _encode_multisend_transactions(actions: List[Dict[str, Any]]) -> bytes:
        encoded = b""
        for action in actions:
            operation = int(action.get("operation", 0))
            if operation not in (0, 1):
                raise ValueError(f"无效的 operation: {operation}")
            to_address = action["to"]
            value = int(action.get("value", 0))
            data_hex = action.get("data", "0x")

            if not isinstance(to_address, str) or not to_address.startswith("0x"):
                raise ValueError(f"无效的地址: {to_address}")

            to_bytes = bytes.fromhex(to_address[2:].zfill(40))
            value_bytes = value.to_bytes(32, byteorder="big")
            data_bytes = HexBytes(data_hex)
            data_length_bytes = len(data_bytes).to_bytes(32, byteorder="big")

            encoded += (
                operation.to_bytes(1, byteorder="big")
                + to_bytes
                + value_bytes
                + data_length_bytes
                + data_bytes
            )

        return encoded

    def _build_function_data(self, contract_function, *args) -> str:
        try:
            tx = contract_function(*args).build_transaction({
                "from": self.wallet_address,
                "gas": 1,
                "gasPrice": 1,
                "nonce": 0
            })
            data = tx.get("data") or tx.get("input")
            if data:
                return data
        except Exception:
            pass

        try:
            return contract_function(*args)._encode_transaction_data()
        except AttributeError as attr_err:
            raise ValueError(f"无法为函数调用生成 calldata: {attr_err}") from attr_err

    @staticmethod
    def _build_signature_bytes(signature) -> bytes:
        r_bytes = signature.r.to_bytes(32, byteorder="big")
        s_bytes = signature.s.to_bytes(32, byteorder="big")
        v = signature.v
        if v in (0, 1):
            v += 27
        v_bytes = v.to_bytes(1, byteorder="big")
        return r_bytes + s_bytes + v_bytes

    @staticmethod
    def _format_token_amount(amount: int, decimals: int) -> str:
        if decimals <= 0:
            return str(amount)
        divisor = 10 ** decimals
        whole = amount // divisor
        fraction = amount % divisor
        if fraction == 0:
            return str(whole)
        fraction_str = str(fraction).rstrip("0")
        return f"{whole}.{fraction_str}"

    def generate_random_username(self) -> str:
        word1 = self.faker.word().lower()
        word2 = self.faker.word().lower()
        number = str(self.faker.random_int(min=1, max=9999))
        return f"{word1}{number}{word2}"
        
    def check_is_new_user(self) -> bool:
        """
        检查是否是新用户
        
        Returns:
            bool: True表示新用户，False表示老用户
        """
        url = f"{self.base_url}/api/bsc/api/v1/user/is/new/user"
        params = {"wallet_address": self.wallet_address}
        
        try:
            response = http_get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
            if data.get("errno") == 0:
                # 根据实际响应结构调整
                result = data.get("result", {})
                is_new = result.get("is_new_user", True)
                print(f"✓ 检查用户状态: {'新用户' if is_new else '老用户'}")
                return is_new
            else:
                print(f"✗ 检查用户状态失败: {data.get('errmsg', '未知错误')}")
                return False
        except Exception as e:
            print(f"✗ 检查用户状态异常: {e}")
            return False
    
    def generate_siwe_message(self, nonce: str, timestamp: int) -> str:
        """
        生成SIWE消息
        
        Args:
            nonce: 随机nonce
            timestamp: 时间戳
            
        Returns:
            SIWE消息字符串
        """
        issued_at = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(timestamp))
        
        siwe_message = f"""app.opinion.trade wants you to sign in with your Ethereum account:
{self.wallet_address}

Welcome to opinion.trade! By proceeding, you agree to our Privacy Policy and Terms of Use.

URI: https://app.opinion.trade
Version: 1
Chain ID: 56
Nonce: {nonce}
Issued At: {issued_at}"""
        
        return siwe_message
    
    def sign_message(self, message: str) -> str:
        """
        签名消息
        
        Args:
            message: 要签名的消息
            
        Returns:
            签名字符串（hex格式，带0x前缀）
        """
        message_encoded = encode_defunct(text=message)
        signed_message = self.account.sign_message(message_encoded)
        return signed_message.signature.hex()
    
    def get_token(self, invite_code: str = "", sources: str = "web") -> Optional[str]:
        """
        通过签名获取token
        
        Args:
            invite_code: 邀请码
            sources: 来源
            
        Returns:
            token字符串，失败返回None
        """
        url = f"{self.base_url}/api/bsc/api/v1/user/token"
        
        # 生成nonce和时间戳
        nonce = str(int(time.time() * 1000000))
        timestamp = int(time.time())
        
        # 生成SIWE消息并签名
        siwe_message = self.generate_siwe_message(nonce, timestamp)
        signature = self.sign_message(siwe_message)
        
        payload = {
            "nonce": nonce,
            "timestamp": timestamp,
            "siwe_message": siwe_message,
            "sign": signature,
            "invite_code": invite_code,
            "sources": sources,
            "sign_in_wallet_plugin": "io.metamask"
        }
        
        try:
            response = http_post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )
            response.raise_for_status()
            data = response.json()
            
            if data.get("errno") == 0:
                result = data.get("result", {})
                self.token = result.get("token")
                expire = result.get("expire")
                print(f"✓ 获取token成功")
                print(f"  地址: {result.get('address')}")
                print(f"  过期时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(expire))}")
                return self.token
            else:
                print(f"✗ 获取token失败: {data.get('errmsg', '未知错误')}")
                return None
        except Exception as e:
            print(f"✗ 获取token异常: {e}")
            return None
    
    def get_multi_signed_wallet_address(self) -> Optional[str]:
        """
        查询代理钱包地址
        """
        if not self.token:
            print("✗ 请先获取token")
            return None

        url = f"{self.base_url}/api/bsc/api/v2/user/{self.wallet_address.lower()}/multiSignedWalletAddress"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }

        try:
            response = http_get(
                url,
                headers=headers,
                timeout=10
            )
            response.raise_for_status()
            data = response.json()

            if data.get("errno") != 0:
                print(f"✗ 查询代理钱包失败: {data.get('errmsg', '未知错误')}")
                return None

            wallets = data.get("result", {}).get("multiSignedWalletAddress", {})
            address = wallets.get(str(self.chain_id)) or ""

            if address:
                print(f"✓ 代理钱包已存在: {address}")
                return address

            print("提示: 未检测到已部署的代理钱包")
            return ""
        except req_exc.HTTPError as http_err:
            self._print_http_error("查询代理钱包", http_err)
            return None
        except Exception as e:
            print(f"✗ 查询代理钱包异常: {e}")
            return None

    def get_proxy_wallet_calldata(self) -> Optional[Dict[str, str]]:
        """
        获取部署代理钱包所需的calldata
        """
        if not self.token:
            print("✗ 请先获取token")
            return None

        url = f"{self.base_url}/api/bsc/api/v2/gnosis_safe/{self.wallet_address.lower()}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }

        try:
            response = http_post(
                url,
                json={},
                headers=headers,
                timeout=10
            )
            response.raise_for_status()
            data = response.json()

            if data.get("errno") != 0:
                print(f"✗ 获取代理钱包calldata失败: {data.get('errmsg', '未知错误')}")
                return None

            result = data.get("result", {})
            calldata = result.get("calldata")
            factory = result.get("gnosis_safe_proxy_factory")

            if not calldata or not factory:
                print("✗ 响应中缺少calldata或工厂合约地址")
                return None

            print("✓ 获取代理钱包部署数据成功")
            return {
                "calldata": calldata,
                "factory": factory,
                "raw": result
            }
        except req_exc.HTTPError as http_err:
            self._print_http_error("获取代理钱包calldata", http_err)
            return None
        except Exception as e:
            print(f"✗ 获取代理钱包calldata异常: {e}")
            return None

    def build_proxy_wallet_authorization_plan(
        self,
        proxy_address: str,
        unlimited_allowance: bool = False
    ) -> Optional[Dict[str, Any]]:
        try:
            settings = self._get_chain_settings()
            web3 = self.web3
            proxy_checksum = self._to_checksum(proxy_address)
            exchange = self._to_checksum(settings["exchange"])
            usdt_address = settings["usdt"]
            conditional_tokens_address = settings["conditional_tokens"]

            usdt_contract = self._get_contract(usdt_address, ERC20_ABI)
            conditional_contract = self._get_contract(conditional_tokens_address, ERC1155_ABI)

            decimals = usdt_contract.functions.decimals().call()
            min_allowance_units = settings.get("min_allowance_units", 1_000_000_000)
            target_multiplier = settings.get("target_allowance_multiplier", 2)
            min_allowance = min_allowance_units * (10 ** decimals)
            if unlimited_allowance:
                target_allowance = (1 << 256) - 1
            else:
                target_allowance = min_allowance * target_multiplier

            allowance_exchange = usdt_contract.functions.allowance(proxy_checksum, exchange).call()
            allowance_conditional = usdt_contract.functions.allowance(
                proxy_checksum,
                self._to_checksum(conditional_tokens_address)
            ).call()
            erc1155_approved = conditional_contract.functions.isApprovedForAll(
                proxy_checksum, exchange
            ).call()

            actions: List[Dict[str, Any]] = []
            descriptions: List[str] = []

            if allowance_exchange < min_allowance:
                if allowance_exchange > 0:
                    reset_data = self._build_function_data(
                        usdt_contract.functions.approve,
                        exchange,
                        0
                    )
                    actions.append({
                        "operation": 0,
                        "to": self._to_checksum(usdt_address),
                        "value": 0,
                        "data": reset_data,
                        "description": f"USDT 授权归零 -> 交易合约 {exchange}"
                    })
                    descriptions.append("USDT 对交易合约授权归零")

                approve_data = self._build_function_data(
                    usdt_contract.functions.approve,
                    exchange,
                    target_allowance
                )
                actions.append({
                    "operation": 0,
                    "to": self._to_checksum(usdt_address),
                    "value": 0,
                    "data": approve_data,
                    "description": f"USDT 授权 -> 交易合约 {exchange}"
                })
                if unlimited_allowance:
                    target_desc = "USDT 授权交易合约为无限额度"
                else:
                    target_desc = (
                        f"USDT 授权交易合约额度至 {self._format_token_amount(target_allowance, decimals)}"
                    )
                descriptions.append(target_desc)

            cond_addr_checksum = self._to_checksum(conditional_tokens_address)

            if allowance_conditional < min_allowance:
                if allowance_conditional > 0:
                    reset_data = self._build_function_data(
                        usdt_contract.functions.approve,
                        cond_addr_checksum,
                        0
                    )
                    actions.append({
                        "operation": 0,
                        "to": self._to_checksum(usdt_address),
                        "value": 0,
                        "data": reset_data,
                        "description": f"USDT 授权归零 -> 条件代币合约 {cond_addr_checksum}"
                    })
                    descriptions.append("USDT 对条件代币合约授权归零")

                approve_data = self._build_function_data(
                    usdt_contract.functions.approve,
                    cond_addr_checksum,
                    target_allowance
                )
                actions.append({
                    "operation": 0,
                    "to": self._to_checksum(usdt_address),
                    "value": 0,
                    "data": approve_data,
                    "description": f"USDT 授权 -> 条件代币合约 {cond_addr_checksum}"
                })
                if unlimited_allowance:
                    target_desc = "USDT 授权条件代币合约为无限额度"
                else:
                    target_desc = (
                        f"USDT 授权条件代币合约额度至 {self._format_token_amount(target_allowance, decimals)}"
                    )
                descriptions.append(target_desc)

            if not erc1155_approved:
                approval_data = self._build_function_data(
                    conditional_contract.functions.setApprovalForAll,
                    exchange,
                    True
                )
                actions.append({
                    "operation": 0,
                    "to": cond_addr_checksum,
                    "value": 0,
                    "data": approval_data,
                    "description": f"ERC1155 设置交易合约 {exchange} 为操作员"
                })
                descriptions.append("为交易合约启用 ERC1155 setApprovalForAll")

            result = {
                "actions": actions,
                "descriptions": descriptions,
                "details": {
                    "decimals": decimals,
                    "min_allowance": min_allowance,
                    "target_allowance": target_allowance,
                    "unlimited_allowance": unlimited_allowance,
                    "allowance_exchange": allowance_exchange,
                    "allowance_conditional": allowance_conditional,
                    "erc1155_approved": erc1155_approved,
                    "exchange": exchange,
                    "usdt": self._to_checksum(usdt_address),
                    "conditional_tokens": cond_addr_checksum,
                }
            }
            return result
        except Exception as e:
            print(f"✗ 构建代理钱包授权计划失败: {e}")
            return None

    def execute_safe_multisend(
        self,
        proxy_address: str,
        actions: List[Dict[str, Any]],
        wait_for_receipt: bool = False
    ) -> Optional[str]:
        if not actions:
            print("提示: 没有需要执行的 Multisend 交易。")
            return None

        try:
            settings = self._get_chain_settings()
            web3 = self.web3
            multisend_address = self._to_checksum(settings["multisend"])
            zero_address = self._to_checksum(self.ZERO_ADDRESS)
            safe_tx_gas = settings.get("safe_tx_gas", 600_000)
            exec_gas_limit = settings.get("exec_transaction_gas_limit", 800_000)

            normalized_actions: List[Dict[str, Any]] = []
            for action in actions:
                normalized_actions.append({
                    "operation": int(action.get("operation", 0)),
                    "to": self._to_checksum(action["to"]),
                    "value": int(action.get("value", 0)),
                    "data": action.get("data", "0x")
                })

            encoded_transactions = self._encode_multisend_transactions(normalized_actions)

            multisend_contract = self._get_contract(multisend_address, MULTISEND_ABI)
            multisend_data = self._build_function_data(
                multisend_contract.functions.multiSend,
                encoded_transactions
            )

            safe_contract = self._get_contract(proxy_address, SAFE_ABI)
            nonce = safe_contract.functions.nonce().call()

            safe_tx_hash = safe_contract.functions.getTransactionHash(
                multisend_address,
                0,
                HexBytes(multisend_data),
                1,
                safe_tx_gas,
                0,
                0,
                zero_address,
                zero_address,
                nonce
            ).call()

            safe_tx_hash = HexBytes(safe_tx_hash)

            try:
                key_obj = getattr(self.account, "_key_obj")
            except AttributeError as attr_err:
                raise AttributeError("无法访问账户私钥对象以签名 Safe 交易") from attr_err

            try:
                signature_obj = key_obj.sign_msg_hash(safe_tx_hash)
            except Exception as sign_err:
                raise ValueError(f"签名 Safe 交易哈希失败: {sign_err}") from sign_err

            signature = type("Signature", (), {
                "r": signature_obj.r,
                "s": signature_obj.s,
                "v": signature_obj.v
            })
            signature_bytes = self._build_signature_bytes(signature)

            gas_price = web3.eth.gas_price
            tx = safe_contract.functions.execTransaction(
                multisend_address,
                0,
                HexBytes(multisend_data),
                1,
                safe_tx_gas,
                0,
                0,
                zero_address,
                zero_address,
                signature_bytes
            ).build_transaction({
                "from": self.wallet_address,
                "nonce": web3.eth.get_transaction_count(self.wallet_address),
                "gas": exec_gas_limit,
                "gasPrice": gas_price,
                "value": 0,
                "chainId": self.chain_id
            })

            signed_tx = self.account.sign_transaction(tx)

            raw_tx = None
            if hasattr(signed_tx, "rawTransaction"):
                raw_tx = signed_tx.rawTransaction
            elif hasattr(signed_tx, "raw_transaction"):
                raw_tx = signed_tx.raw_transaction
            elif isinstance(signed_tx, dict):
                raw_tx = signed_tx.get("rawTransaction") or signed_tx.get("raw_transaction")
            elif isinstance(signed_tx, (list, tuple)) and signed_tx:
                raw_tx = signed_tx[0]

            if raw_tx is None:
                raise ValueError("签名结果缺少 rawTransaction 字段，无法发送交易。")

            tx_hash = web3.eth.send_raw_transaction(raw_tx)
            tx_hash_hex = web3.to_hex(tx_hash)
            print(f"✓ Multisend 交易已发送: {tx_hash_hex}")

            if wait_for_receipt:
                print("等待授权交易上链...")
                receipt = web3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
                status = receipt.get("status")
                if status == 1:
                    print("✓ 授权交易执行成功")
                else:
                    print("✗ 授权交易执行失败")

            return tx_hash_hex
        except Exception as e:
            print(f"✗ 执行 Multisend 交易失败: {e}")
            return None

    def ensure_proxy_wallet_approvals(
        self,
        proxy_address: str,
        auto_execute: bool = False,
        wait_for_receipt: bool = False,
        unlimited_allowance: bool = False
    ) -> bool:
        if not proxy_address:
            print("✗ 未找到代理钱包地址，无法检查授权。")
            return False

        plan = self.build_proxy_wallet_authorization_plan(
            proxy_address,
            unlimited_allowance=unlimited_allowance
        )
        if plan is None:
            return False

        details = plan["details"]
        allowance_exchange = details["allowance_exchange"]
        allowance_conditional = details["allowance_conditional"]
        decimals = details["decimals"]
        min_allowance = details["min_allowance"]
        target_allowance = details["target_allowance"]
        unlimited = details.get("unlimited_allowance", False)
        exchange = details["exchange"]
        conditional_tokens = details["conditional_tokens"]

        print("代理钱包授权状态:")
        print(f"  USDT -> 交易合约({exchange}) 授权: {allowance_exchange} "
              f"({self._format_token_amount(allowance_exchange, decimals)})")
        print(f"  USDT -> 条件代币合约({conditional_tokens}) 授权: {allowance_conditional} "
              f"({self._format_token_amount(allowance_conditional, decimals)})")
        print(f"  ERC1155 setApprovalForAll: {'已开启' if details['erc1155_approved'] else '未开启'}")
        print(f"  推荐最小授权额度: {min_allowance} "
              f"({self._format_token_amount(min_allowance, decimals)})")
        if unlimited:
            print("  目标授权额度: 无限授权 (2^256 - 1)")
        else:
            print(f"  目标授权额度: {target_allowance} "
                  f"({self._format_token_amount(target_allowance, decimals)})")

        actions = plan["actions"]
        descriptions = plan["descriptions"]

        if not actions:
            print("✓ 代理钱包授权已满足，无需更新。")
            return True

        print("待执行的授权操作:")
        for desc in descriptions:
            print(f"  - {desc}")

        if not auto_execute:
            print("提示: 已生成授权操作计划，但当前未自动执行，请手动完成或启用自动执行。")
            return False

        tx_hash = self.execute_safe_multisend(
            proxy_address=proxy_address,
            actions=actions,
            wait_for_receipt=wait_for_receipt
        )

        if not tx_hash:
            print("✗ 授权交易未能成功发送。")
            return False

        time.sleep(3)
        # 再次检查确保授权已生效
        follow_up_plan = self.build_proxy_wallet_authorization_plan(
            proxy_address,
            unlimited_allowance=unlimited_allowance
        )
        if follow_up_plan and not follow_up_plan["actions"]:
            print("✓ 授权状态已更新。")
            return True

        print("✗ 授权状态仍未满足，请稍后重试或手动检查。")
        return False

    def get_trader_referral_status(self, address: str) -> Optional[Dict[str, Any]]:
        try:
            settings = self._get_chain_settings()
            referral_contract = self._get_contract(
                settings["referral_contract"],
                REFERRAL_CONTRACT_ABI
            )
            result = referral_contract.functions.getTraderReferralStatus(
                self._to_checksum(address)
            ).call()

            if not result:
                print("提示: 合约未返回推荐状态。")
                return None

            info_tuple, is_discount_active, remaining_time = result
            if not isinstance(info_tuple, (list, tuple)) or len(info_tuple) < 2:
                print("提示: 推荐状态返回结构异常。")
                return None

            referrer_address = info_tuple[0]
            activated_at = info_tuple[1]

            status = {
                "referrer": referrer_address,
                "activatedAt": activated_at,
                "isDiscountActive": bool(is_discount_active),
                "remainingDiscountTime": remaining_time
            }
            return status
        except Exception as e:
            print(f"✗ 查询推荐状态失败: {e}")
            return None

    def display_trader_referral_status(self, status: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if status is None:
            status = self.get_trader_referral_status(self.wallet_address)
        if status is None:
            print("提示: 未能获取推荐状态。")
            return None

        referrer = status.get("referrer")
        activated_at = status.get("activatedAt")
        is_discount_active = status.get("isDiscountActive")
        remaining_time = status.get("remainingDiscountTime")

        print("推荐状态概览:")
        print(f"  邀请人地址: {referrer}")
        print(f"  激活时间(Unix): {activated_at}")
        print(f"  折扣是否生效: {'是' if is_discount_active else '否'}")
        print(f"  剩余折扣时间: {remaining_time} 秒")
        return status

    def request_referral_binding(self, referral_code: str) -> Optional[Dict[str, Any]]:
        if not self.token:
            print("✗ 绑定邀请码前需要先获取 token。")
            return None

        url = f"{self.base_url}/api/bsc/api/v2/referral/bind-to-referrer"
        payload = {
            "referralCode": referral_code,
            "chainId": str(self.chain_id)
        }
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }

        try:
            response = http_post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            if data.get("errno") != 0:
                print(f"✗ 请求绑定邀请码失败: {data.get('errmsg', '未知错误')}")
                return None
            result = data.get("result")
            if not result:
                print("✗ 绑定返回结果为空。")
                return None
            return result
        except Exception as e:
            print(f"✗ 请求绑定邀请码异常: {e}")
            return None

    def send_bind_to_referrer_transaction(self, tx_object: Dict[str, Any], wait_for_receipt: bool = True) -> Optional[str]:
        try:
            web3 = self.web3
            settings = self._get_chain_settings()
            referral_contract = self._get_contract(settings["referral_contract"], REFERRAL_CONTRACT_ABI)

            trader = self._to_checksum(tx_object["trader"])
            referrer = self._to_checksum(tx_object["referrer"])
            deadline = int(tx_object["deadline"])
            signature_hex = tx_object["signature"]
            signature_bytes = HexBytes(signature_hex)

            if trader.lower() != self.wallet_address.lower():
                print("✗ 绑定返回的 trader 与当前钱包不匹配。")
                return None

            auth_struct = (trader, referrer, deadline, signature_bytes)
            data = self._build_function_data(referral_contract.functions.bindToReferrer, auth_struct)

            tx_dict = {
                "from": self.wallet_address,
                "to": referral_contract.address,
                "value": 0,
                "data": data,
                "nonce": web3.eth.get_transaction_count(self.wallet_address),
                "gasPrice": web3.eth.gas_price,
                "chainId": self.chain_id
            }

            try:
                estimated_gas = web3.eth.estimate_gas(tx_dict)
                tx_dict["gas"] = int(estimated_gas * 1.1)
            except Exception as estimate_error:
                print(f"警告: Gas 预估失败，使用默认值 300000: {estimate_error}")
                tx_dict["gas"] = 300000

            signed_tx = self.account.sign_transaction(tx_dict)

            raw_tx = None
            if hasattr(signed_tx, "rawTransaction"):
                raw_tx = signed_tx.rawTransaction
            elif hasattr(signed_tx, "raw_transaction"):
                raw_tx = signed_tx.raw_transaction
            elif isinstance(signed_tx, dict):
                raw_tx = signed_tx.get("rawTransaction") or signed_tx.get("raw_transaction")
            elif isinstance(signed_tx, (list, tuple)) and signed_tx:
                raw_tx = signed_tx[0]

            if raw_tx is None:
                raise ValueError("签名结果缺少 rawTransaction 字段，无法发送交易。")

            tx_hash = web3.eth.send_raw_transaction(raw_tx)
            tx_hash_hex = web3.to_hex(tx_hash)
            print(f"✓ 邀请绑定交易已发送: {tx_hash_hex}")

            if wait_for_receipt:
                print("等待绑定交易上链...")
                receipt = web3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
                status = receipt.get("status")
                if status == 1:
                    print("✓ 邀请绑定交易执行成功")
                else:
                    print("✗ 邀请绑定交易执行失败")

            return tx_hash_hex
        except Exception as e:
            print(f"✗ 发送绑定交易失败: {e}")
            return None

    def bind_referral_if_needed(self, referral_code: str) -> bool:
        status = self.get_trader_referral_status(self.wallet_address)
        status = self.display_trader_referral_status(status)

        if status and status.get("referrer") and status["referrer"].lower() != self.ZERO_ADDRESS.lower():
            print("提示: 当前地址已存在邀请人，跳过绑定。")
            return True

        if not referral_code:
            print("提示: 未提供邀请码，且当前无邀请人，跳过绑定。")
            return True

        binding_result = self.request_referral_binding(referral_code)
        if not binding_result:
            return False

        tx_object = binding_result.get("tx_object")
        if not tx_object:
            print("✗ 绑定返回缺少 tx_object。")
            return False

        tx_hash = self.send_bind_to_referrer_transaction(tx_object, wait_for_receipt=True)
        if not tx_hash:
            return False

        # 再次查询状态
        final_status = self.get_trader_referral_status(self.wallet_address)
        self.display_trader_referral_status(final_status)

        if final_status and final_status.get("referrer") and final_status["referrer"].lower() != self.ZERO_ADDRESS.lower():
            print("✓ 邀请绑定已完成。")
            return True

        print("✗ 邀请绑定后状态仍未更新，请手动检查。")
        return False

    def deploy_proxy_wallet(self, calldata: str, factory_address: str, wait_for_receipt: bool = False) -> Optional[str]:
        """
        根据calldata调用Gnosis Safe Proxy Factory部署代理钱包
        """
        try:
            web3 = self.web3
        except Exception as exc:
            print(f"✗ 初始化 Web3 失败: {exc}")
            return None

        try:
            factory_checksum = web3.to_checksum_address(factory_address)
            sender = web3.to_checksum_address(self.wallet_address)
        except Exception as checksum_error:
            print(f"✗ 地址格式错误: {checksum_error}")
            return None

        try:
            nonce = web3.eth.get_transaction_count(sender)
            gas_price = web3.eth.gas_price

            tx_dict = {
                "from": sender,
                "to": factory_checksum,
                "value": 0,
                "data": calldata,
                "nonce": nonce,
                "gasPrice": gas_price,
                "chainId": self.chain_id
            }

            try:
                estimated_gas = web3.eth.estimate_gas(tx_dict)
                tx_dict["gas"] = int(estimated_gas * 1.1)
            except Exception as estimate_error:
                print(f"警告: Gas 预估失败，使用默认值 800000: {estimate_error}")
                tx_dict["gas"] = 800000

            signed_tx = self.account.sign_transaction(tx_dict)

            raw_tx = None
            if hasattr(signed_tx, "rawTransaction"):
                raw_tx = signed_tx.rawTransaction
            elif hasattr(signed_tx, "raw_transaction"):
                raw_tx = signed_tx.raw_transaction
            elif isinstance(signed_tx, dict):
                raw_tx = signed_tx.get("rawTransaction") or signed_tx.get("raw_transaction")
            elif isinstance(signed_tx, (list, tuple)) and signed_tx:
                raw_tx = signed_tx[0]

            if raw_tx is None:
                raise ValueError("签名结果缺少 rawTransaction 字段，无法发送交易。")

            tx_hash = web3.eth.send_raw_transaction(raw_tx)
            tx_hash_hex = web3.to_hex(tx_hash)
            print(f"✓ 代理钱包部署交易已发送: {tx_hash_hex}")

            if wait_for_receipt:
                print("等待交易上链...")
                receipt = web3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
                status = receipt.get("status")
                if status == 1:
                    print("✓ 代理钱包部署交易已上链成功")
                else:
                    print("✗ 代理钱包部署交易执行失败")

            return tx_hash_hex
        except Exception as e:
            print(f"✗ 部署代理钱包失败: {e}")
            return None

    def ensure_proxy_wallet(self, auto_deploy: bool = False, wait_for_receipt: bool = False) -> Optional[str]:
        """
        确保代理钱包已创建
        """
        existing = self.get_multi_signed_wallet_address()
        if existing:
            return existing
        if existing is None:
            return None

        if not auto_deploy:
            deployment = self.get_proxy_wallet_calldata()
            if deployment:
                print("提示: 请使用返回的calldata自行在链上发送交易完成代理钱包部署")
                print(f"  工厂合约: {deployment['factory']}")
                print(f"  Calldata: {deployment['calldata'][:66]}... (长度: {len(deployment['calldata'])})")
            return ""

        deployment = self.get_proxy_wallet_calldata()
        if not deployment:
            return None

        tx_hash = self.deploy_proxy_wallet(
            calldata=deployment["calldata"],
            factory_address=deployment["factory"],
            wait_for_receipt=wait_for_receipt
        )

        if not tx_hash:
            return None

        settings = self._get_chain_settings()
        attempts = settings.get("post_deploy_poll_attempts", 6)
        interval = settings.get("post_deploy_poll_interval", 5)

        for attempt in range(attempts):
            time.sleep(interval)
            refreshed = self.get_multi_signed_wallet_address()
            if refreshed:
                print(f"✓ 成功获取代理钱包地址: {refreshed}")
                return refreshed
            if refreshed is None:
                print("提示: 查询代理钱包地址时出现异常，将继续尝试。")

        print("提示: 部署交易已发送，但尚未在后端查询到代理钱包地址，请稍后手动检查。")
        return ""
    
    def update_username(
        self,
        username: str,
        introduction: str = "",
        invite_code: str = "",
        sources: str = "web",
        avatar_url: str = ""
    ) -> bool:
        """
        更新用户名
        
        Args:
            username: 用户名
            introduction: 简介
            invite_code: 邀请码
            sources: 来源
            avatar_url: 头像URL
            
        Returns:
            bool: 是否成功
        """
        if not self.token:
            print("✗ 请先获取token")
            return False
        
        url = f"{self.base_url}/api/bsc/api/v2/user/{self.wallet_address.lower()}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "introduction": introduction,
            "userName": username,
            "inviteCode": invite_code,
            "sources": sources,
            "avatarUrl": avatar_url
        }
        
        try:
            response = http_put(
                url,
                json=payload,
                headers=headers,
                timeout=10
            )
            response.raise_for_status()
            data = response.json()
            
            if data.get("errno") == 0:
                print(f"✓ 更新用户名成功: {username}")
                return True
            else:
                print(f"✗ 更新用户名失败: {data.get('errmsg', '未知错误')}")
                return False
        except Exception as e:
            print(f"✗ 更新用户名异常: {e}")
            return False
    
    def register(
        self,
        invite_code: str = "",
        introduction: str = "",
        avatar_url: str = "",
        referral_code: str = ""
    ) -> Optional[Dict[str, Any]]:
        """
        完整的注册流程
        
        Args:
            invite_code: 邀请码（可选）
            introduction: 简介，可选
            avatar_url: 头像URL，可选
            referral_code: 推荐邀请码（可选）
            
        Returns:
            dict: 包含钱包地址、代理钱包地址、token等信息；失败返回None
        """
        print(f"开始注册流程...")
        print(f"钱包地址: {self.wallet_address}")
        print("-" * 50)
        
        # 1. 检查是否是新用户
        is_new = self.check_is_new_user()
        
        # 2. 获取token
        token = self.get_token(invite_code=invite_code)
        if not token:
            return None
        
        # 3. 自动生成用户名并更新，若冲突重试
        username: Optional[str] = None
        for attempt in range(5):
            candidate = self.generate_random_username()
            print(f"尝试设置用户名: {candidate}")
            if self.update_username(
                username=candidate,
                invite_code=invite_code,
                introduction=introduction,
                avatar_url=avatar_url
            ):
                username = candidate
                break
            time.sleep(1)

        if username is None:
            print("✗ 多次尝试设置用户名均失败。")
            return None

        print("-" * 50)
        print(f"✓ 注册流程完成，最终用户名: {username}")

        # 4. 确保代理钱包存在（部署并等待上链结果）
        proxy_address: Optional[str] = None
        for attempt in range(3):
            proxy_address = self.ensure_proxy_wallet(
                auto_deploy=True,
                wait_for_receipt=True
            )
            if proxy_address:
                break
            print("提示: 未能立即获取代理钱包地址，稍后重试...")
            time.sleep(5)

        if not proxy_address:
            print("✗ 无法确认代理钱包已创建，请稍后手动检查。")
            return None

        print(f"✓ 代理钱包已就绪: {proxy_address}")

        # 5. 确保授权完整（无限额度），需等待交易确认
        approvals_ok = self.ensure_proxy_wallet_approvals(
            proxy_address=proxy_address,
            auto_execute=True,
            wait_for_receipt=True,
            unlimited_allowance=True
        )

        if not approvals_ok:
            print("✗ 代理钱包授权未完成，请手动核实。")
            return None

        print("✓ 代理钱包授权已全部完成。")
        # TODO: 绑定折扣逻辑暂时禁用
        # referral_ok = self.bind_referral_if_needed(referral_code)
        # if not referral_ok:
        #     print("✗ 邀请绑定流程未完成。")
        #     return None

        referral_status = self.display_trader_referral_status()

        print("-" * 50)
        print("🎉 全部流程完成！")
        return {
            "wallet_address": self.wallet_address,
            "proxy_address": proxy_address,
            "token": self.token,
            "username": username,
            "referral_status": referral_status,
        }


def main():
    pk_path = PK_FILE_DEFAULT
    db_path = DB_PATH_DEFAULT
    invite_code = DEFAULT_INVITE_CODE
    introduction = DEFAULT_INTRODUCTION
    avatar_url = DEFAULT_AVATAR_URL
    referral_code = DEFAULT_REFERRAL_CODE

    try:
        private_keys = load_private_keys_from_txt(pk_path)
    except Exception as e:
        print(f"✗ 读取私钥文件失败: {e}")
        return

    if not private_keys:
        print("✗ 未找到任何私钥，请在 pk.txt 中填写。")
        return

    init_database(db_path)

    total = len(private_keys)
    print(f"共读取到 {total} 个私钥，将依次执行注册流程。")

    for idx, pk in enumerate(private_keys, start=1):
        print("\n" + "=" * 60)
        print(f"开始处理第 {idx}/{total} 个私钥")
        print("=" * 60)

        try:
            register = OpinionRegister(private_key=pk)

            result = register.register(
                invite_code=invite_code,
                introduction=introduction,
                avatar_url=avatar_url,
                referral_code=referral_code
            )

            if result and result.get("wallet_address"):
                save_registration(
                    db_path=db_path,
                    private_key=pk,
                    wallet_address=str(result.get("wallet_address")),
                    proxy_address=result.get("proxy_address"),
                    token=result.get("token"),
                    username=result.get("username"),
                )
                print("✓ 注册信息已保存到数据库。")
            else:
                print("✗ 注册流程失败。")
        except Exception as e:
            print(f"✗ 处理该私钥时发生异常: {e}")

    print("\n所有私钥处理完成。注册记录已写入数据库。")


if __name__ == "__main__":
    main()

