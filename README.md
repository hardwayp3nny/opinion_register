# Opinion.trade 自动化注册工具

自动化完成 Opinion.trade 链上项目的注册流程。

## 功能

1. 检查是否是新用户
2. 使用私钥签名SIWE消息获取token
3. 更新用户名

## 安装依赖

```bash
pip install -r requirements.txt
```

## 使用方法

### 方式1: 命令行使用

```bash
python auto_register.py <私钥> <用户名> [邀请码]
```

示例：
```bash
python auto_register.py 0x1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef testuser
```

### 方式2: Python代码中使用

```python
from auto_register import OpinionRegister

# 初始化（使用私钥）
register = OpinionRegister(private_key="0x你的私钥")

# 执行完整注册流程
register.register(
    username="testuser",
    invite_code="",  # 可选
    introduction="",  # 可选
    avatar_url=""  # 可选
)

# 或者分步执行
register.check_is_new_user()
register.get_token()
register.update_username("testuser")
```

## 注意事项

- 私钥请妥善保管，不要泄露
- 建议在安全环境中使用
- 确保网络连接正常

