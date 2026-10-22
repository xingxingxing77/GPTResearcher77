import re

def sanitize_filename(filename: str) -> str:
    """
    清理给定文件名，将 Windows 文件路径中的非法字符替换为下划线（'_'）。
    
    该函数通过移除或替换 Windows 文件路径不允许的字符，
    保证文件名在所有操作系统上都可用。具体会替换以下字符：
    < > : " / \ | ? *

    参数：
    filename (str): 待清理的原始文件名。

    Returns:
    str: 将非法字符替换为下划线后的文件名。
    
    示例：
    >>> sanitize_filename('invalid:file/name*example?.txt')
    'invalid_file_name_example_.txt'
    
    >>> sanitize_filename('valid_filename.txt')
    'valid_filename.txt'
    """
    return re.sub(r'[<>:"/\\|?*]', '_', filename)
