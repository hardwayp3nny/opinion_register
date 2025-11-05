#!/usr/bin/env python3
"""
Opinion.trade 自动化注册脚本
使用私钥自动完成注册流程
"""
import requests
import time
import json
from eth_account import Account
from eth_account.messages import encode_defunct
from typing import Dict, Optional


class OpinionRegister:
    def __init__(self, private_key: str, base_url: str = "https://proxy.opinion.trade:8443"):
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
        
    def check_is_new_user(self) -> bool:
        """
        检查是否是新用户
        
        Returns:
            bool: True表示新用户，False表示老用户
        """
        url = f"{self.base_url}/api/bsc/api/v1/user/is/new/user"
        params = {"wallet_address": self.wallet_address}
        
        try:
            response = requests.get(url, params=params, timeout=10)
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
            response = requests.post(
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
            response = requests.put(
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
    
    def register(self, username: str, invite_code: str = "", **kwargs) -> bool:
        """
        完整的注册流程
        
        Args:
            username: 用户名
            invite_code: 邀请码（可选）
            **kwargs: 其他参数（introduction, avatar_url等）
            
        Returns:
            bool: 是否成功
        """
        print(f"开始注册流程...")
        print(f"钱包地址: {self.wallet_address}")
        print("-" * 50)
        
        # 1. 检查是否是新用户
        is_new = self.check_is_new_user()
        
        # 2. 获取token
        token = self.get_token(invite_code=invite_code)
        if not token:
            return False
        
        # 3. 更新用户名
        success = self.update_username(
            username=username,
            invite_code=invite_code,
            introduction=kwargs.get("introduction", ""),
            avatar_url=kwargs.get("avatar_url", "")
        )
        
        print("-" * 50)
        if success:
            print("✓ 注册流程完成！")
        else:
            print("✗ 注册流程失败")
        
        return success


def main():
    """
    主函数 - 示例用法
    """
    import sys
    
    if len(sys.argv) < 3:
        print("用法: python auto_register.py <私钥> <用户名> [邀请码]")
        print("示例: python auto_register.py 0x1234...abcd testuser")
        sys.exit(1)
    
    private_key = sys.argv[1]
    username = sys.argv[2]
    invite_code = sys.argv[3] if len(sys.argv) > 3 else ""
    
    # 创建注册客户端并执行注册
    register = OpinionRegister(private_key)
    register.register(username=username, invite_code=invite_code)


if __name__ == "__main__":
    main()

