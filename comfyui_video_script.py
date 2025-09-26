#!/usr/bin/env python3
"""
ComfyUI Video Generation Script
Automatically processes text prompts through ComfyUI video generation workflow
"""

import json
import os
import glob
import time
import requests
import websocket
import threading
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import sys
import re

class ComfyUIClient:
    def __init__(self, server_address: str = "127.0.0.1:8188"):
        self.server_address = server_address
        self.client_id = f"python_client_{int(time.time())}"
        self.ws = None
        self.current_prompt_id = None
        self.execution_complete = False
        
    def connect_websocket(self):
        """Connect to ComfyUI WebSocket for real-time updates"""
        try:
            ws_url = f"ws://{self.server_address}/ws?clientId={self.client_id}"
            self.ws = websocket.WebSocketApp(
                ws_url,
                on_message=self.on_message,
                on_error=self.on_error,
                on_close=self.on_close
            )
            
            # Start WebSocket in a separate thread
            ws_thread = threading.Thread(target=self.ws.run_forever)
            ws_thread.daemon = True
            ws_thread.start()
            
            # Give WebSocket time to connect
            time.sleep(1)
            print(f"✓ Connected to ComfyUI WebSocket at {ws_url}")
            return True
            
        except Exception as e:
            print(f"✗ Failed to connect to WebSocket: {e}")
            return False
    
    def on_message(self, ws, message):
        """Handle WebSocket messages from ComfyUI"""
        try:
            data = json.loads(message)
            msg_type = data.get('type')
            
            if msg_type == 'executing':
                node_id = data.get('data', {}).get('node')
                if node_id is None and self.current_prompt_id:
                    # Execution completed
                    self.execution_complete = True
                    
        except json.JSONDecodeError:
            pass
    
    def on_error(self, ws, error):
        """Handle WebSocket errors"""
        # Only log significant errors, ignore codec/encoding issues
        error_str = str(error)
        if "codec" not in error_str.lower() and "decode" not in error_str.lower():
            print(f"WebSocket error: {error}")
    
    def on_close(self, ws, close_status_code, close_msg):
        """Handle WebSocket close"""
        pass
    
    def queue_prompt(self, prompt_data: Dict[str, Any]) -> Optional[str]:
        """Queue a prompt for execution"""
        try:
            url = f"http://{self.server_address}/prompt"
            data = {
                "prompt": prompt_data,
                "client_id": self.client_id
            }
            
            response = requests.post(url, json=data, timeout=30)
            response.raise_for_status()
            
            result = response.json()
            prompt_id = result.get('prompt_id')
            
            if not prompt_id:
                print(f"✗ Failed to queue prompt: No prompt_id returned")
                return None
                
            print(f"✓ Prompt queued with ID: {prompt_id}")
            return prompt_id
            
        except requests.exceptions.RequestException as e:
            print(f"✗ Failed to queue prompt: {e}")
            return None
        except json.JSONDecodeError as e:
            print(f"✗ Invalid JSON response: {e}")
            return None
    
    def wait_for_completion(self, prompt_id: str, timeout: int = 600) -> bool:
        """Wait for prompt execution to complete"""
        self.current_prompt_id = prompt_id
        self.execution_complete = False
        
        start_time = time.time()
        
        while not self.execution_complete:
            if time.time() - start_time > timeout:
                print(f"✗ Timeout waiting for prompt {prompt_id} to complete")
                return False
                
            time.sleep(1)
        
        print(f"✓ Prompt {prompt_id} completed")
        return True

def load_workflow(json_file: str) -> Optional[Dict[str, Any]]:
    """Load the ComfyUI workflow JSON file"""
    try:
        if not os.path.exists(json_file):
            print(f"✗ Workflow file not found: {json_file}")
            return None
            
        with open(json_file, 'r', encoding='utf-8') as f:
            workflow = json.load(f)
            
        print(f"✓ Loaded workflow from {json_file}")
        return workflow
        
    except json.JSONDecodeError as e:
        print(f"✗ Invalid JSON in workflow file: {e}")
        return None
    except Exception as e:
        print(f"✗ Failed to load workflow: {e}")
        return None

def natural_sort_key(filename: str) -> List:
    """Create a sort key for natural/numeric sorting of filenames"""
    # Split the filename into text and number parts
    parts = re.split(r'(\d+)', filename)
    # Convert numeric parts to integers for proper sorting
    return [int(part) if part.isdigit() else part for part in parts]

def find_prompt_files() -> List[str]:
    """Find all prompt*.txt files in current directory"""
    pattern = "prompt*.txt"
    files = glob.glob(pattern)
    
    # Sort naturally so prompt1.txt comes before prompt10.txt
    files.sort(key=natural_sort_key)
    
    if not files:
        print(f"✗ No prompt files found matching pattern: {pattern}")
        return []
    
    print(f"✓ Found {len(files)} prompt files: {', '.join(files)}")
    return files

def load_prompt(filename: str) -> Optional[str]:
    """Load prompt text from file"""
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            prompt = f.read().strip()
            
        if not prompt:
            print(f"✗ Empty prompt file: {filename}")
            return None
            
        return prompt
        
    except Exception as e:
        print(f"✗ Failed to load prompt from {filename}: {e}")
        return None

def convert_workflow_to_api_format(workflow: Dict[str, Any]) -> Dict[str, Any]:
    """Convert ComfyUI workflow format to API format"""
    if 'nodes' not in workflow:
        # Already in API format, return as-is
        return workflow
    
    # Node types that should be skipped (documentation/UI only)
    skip_node_types = {
        'MarkdownNote', 'Note', 'Reroute'
    }
    
    api_format = {}
    
    # Convert nodes array to dictionary format
    for node in workflow['nodes']:
        # Skip non-executable nodes
        if node['type'] in skip_node_types:
            continue
            
        # Skip nodes with mode=4 (bypassed/disabled nodes)
        if node.get('mode') == 4:
            continue
            
        node_id = str(node['id'])
        api_node = {
            'class_type': node['type'],
            'inputs': {}
        }
        
        # Handle widget values
        if 'widgets_values' in node and node['widgets_values']:
            # Map widgets to inputs - this is node-type specific
            if node['type'] == 'CLIPTextEncode' and len(node['widgets_values']) > 0:
                api_node['inputs']['text'] = node['widgets_values'][0]
            elif node['type'] == 'CLIPLoader' and len(node['widgets_values']) >= 3:
                api_node['inputs'].update({
                    'clip_name': node['widgets_values'][0],
                    'type': node['widgets_values'][1]  # "wan"
                })
                # Add default type if missing
                if len(node['widgets_values']) > 2:
                    api_node['inputs']['type'] = node['widgets_values'][1]
            elif node['type'] == 'UNETLoader' and len(node['widgets_values']) >= 2:
                api_node['inputs'].update({
                    'unet_name': node['widgets_values'][0],
                    'weight_dtype': node['widgets_values'][1]  # "default"
                })
            elif node['type'] == 'VAELoader' and len(node['widgets_values']) > 0:
                api_node['inputs']['vae_name'] = node['widgets_values'][0]
            elif node['type'] == 'KSamplerAdvanced' and len(node['widgets_values']) >= 10:
                api_node['inputs'].update({
                    'add_noise': node['widgets_values'][0],
                    'noise_seed': node['widgets_values'][1],  # Add missing noise_seed
                    'seed': node['widgets_values'][1],
                    'control_after_generate': node['widgets_values'][2],  # "randomize"
                    'steps': node['widgets_values'][3],
                    'cfg': node['widgets_values'][4],
                    'sampler_name': node['widgets_values'][5],
                    'scheduler': node['widgets_values'][6],
                    'start_at_step': node['widgets_values'][7],
                    'end_at_step': node['widgets_values'][8],
                    'return_with_leftover_noise': node['widgets_values'][9]
                })
            elif node['type'] == 'EmptyHunyuanLatentVideo' and len(node['widgets_values']) >= 4:
                api_node['inputs'].update({
                    'width': node['widgets_values'][0],
                    'height': node['widgets_values'][1],
                    'length': node['widgets_values'][2],
                    'batch_size': node['widgets_values'][3]
                })
            elif node['type'] == 'ModelSamplingSD3' and len(node['widgets_values']) > 0:
                api_node['inputs']['shift'] = node['widgets_values'][0]
            elif node['type'] == 'LoraLoaderModelOnly' and len(node['widgets_values']) >= 2:
                api_node['inputs'].update({
                    'lora_name': node['widgets_values'][0],
                    'strength_model': node['widgets_values'][1]
                })
            elif node['type'] == 'CreateVideo' and len(node['widgets_values']) > 0:
                api_node['inputs'].update({
                    'fps': node['widgets_values'][0],  # Changed from frame_rate to fps
                    'frame_rate': node['widgets_values'][0]
                })
            elif node['type'] == 'SaveVideo' and len(node['widgets_values']) >= 3:
                api_node['inputs'].update({
                    'filename_prefix': node['widgets_values'][0],
                    'format': node['widgets_values'][1],  # "auto"
                    'codec': node['widgets_values'][2]   # "auto"
                })
            elif node['type'] == 'SaveImage' and len(node['widgets_values']) > 0:
                api_node['inputs']['filename_prefix'] = node['widgets_values'][0]
        
        # Handle node connections (inputs from other nodes)
        if 'inputs' in node:
            for input_def in node['inputs']:
                if 'link' in input_def and input_def['link'] is not None:
                    # Find the source node and output slot
                    link_id = input_def['link']
                    for link in workflow.get('links', []):
                        if link[0] == link_id:  # link format: [id, origin_id, origin_slot, target_id, target_slot, type]
                            source_node_id = str(link[1])
                            source_slot = link[2]
                            api_node['inputs'][input_def['name']] = [source_node_id, source_slot]
                            break
        
        api_format[node_id] = api_node
    
    return api_format

def update_workflow_prompt(workflow: Dict[str, Any], new_prompt: str) -> Dict[str, Any]:
    """Update the workflow with a new prompt"""
    try:
        # Convert to API format first
        api_workflow = convert_workflow_to_api_format(workflow)
        
        # Find and update the CLIP Text Encode (Positive Prompt) node
        found = False
        
        # Look through the original workflow nodes to find the right one
        if 'nodes' in workflow:
            for node in workflow['nodes']:
                if (node.get('title') == "CLIP Text Encode (Positive Prompt)" and 
                    node.get('type') == "CLIPTextEncode"):
                    
                    node_id = str(node['id'])
                    if node_id in api_workflow:
                        api_workflow[node_id]['inputs']['text'] = new_prompt
                        found = True
                        print(f"✓ Updated prompt in node {node_id}")
                        break
        
        if not found:
            print("⚠ Warning: Could not find CLIP Text Encode (Positive Prompt) node")
            # List available nodes for debugging
            if 'nodes' in workflow:
                print("Available nodes with titles:")
                for node in workflow['nodes']:
                    if 'title' in node:
                        print(f"  - {node['id']}: {node.get('title')} (type: {node.get('type', 'unknown')})")
            
        return api_workflow
        
    except Exception as e:
        print(f"✗ Failed to update workflow prompt: {e}")
        return workflow

def format_time(seconds: float) -> str:
    """Format time duration for display"""
    if seconds < 60:
        return f"{seconds:.1f}s"
    elif seconds < 3600:
        minutes = seconds / 60
        return f"{minutes:.1f}m"
    else:
        hours = seconds / 3600
        return f"{hours:.1f}h"

def main():
    """Main execution function"""
    print("🎬 ComfyUI Video Generation Script")
    print("=" * 50)
    
    # Configuration
    workflow_file = "video_wan2_2_14B_t2v.json"
    server_address = "127.0.0.1:8188"
    
    # Load workflow
    workflow = load_workflow(workflow_file)
    if not workflow:
        sys.exit(1)
    
    # Find prompt files
    prompt_files = find_prompt_files()
    if not prompt_files:
        sys.exit(1)
    
    # Initialize ComfyUI client
    client = ComfyUIClient(server_address)
    if not client.connect_websocket():
        print("⚠ Warning: WebSocket connection failed, progress tracking may be limited")
    
    # Process each prompt
    total_files = len(prompt_files)
    completed = 0
    total_time = 0
    
    print(f"\n🚀 Processing {total_files} prompts...")
    print("-" * 50)
    
    for i, prompt_file in enumerate(prompt_files, 1):
        print(f"\n[{i}/{total_files}] Processing: {prompt_file}")
        
        # Load prompt
        prompt_text = load_prompt(prompt_file)
        if not prompt_text:
            print(f"⏭ Skipping {prompt_file}")
            continue
        
        print(f"📝 Prompt: {prompt_text[:100]}{'...' if len(prompt_text) > 100 else ''}")
        
        # Update workflow
        updated_workflow = update_workflow_prompt(workflow, prompt_text)
        
        # Queue prompt
        start_time = time.time()
        prompt_id = client.queue_prompt(updated_workflow)
        
        if not prompt_id:
            print(f"⏭ Skipping {prompt_file} due to queue error")
            continue
        
        # Wait for completion
        print("⏳ Waiting for completion...")
        success = client.wait_for_completion(prompt_id)
        
        end_time = time.time()
        duration = end_time - start_time
        total_time += duration
        completed += 1
        
        if success:
            print(f"✅ Completed in {format_time(duration)}")
        else:
            print(f"❌ Failed or timed out after {format_time(duration)}")
        
        # Calculate and display progress
        remaining = total_files - completed
        if completed > 0:
            avg_time = total_time / completed
            estimated_remaining = avg_time * remaining
            
            print(f"📊 Progress: {completed}/{total_files} completed")
            print(f"⏱ Average time per prompt: {format_time(avg_time)}")
            print(f"🔮 Estimated time remaining: {format_time(estimated_remaining)}")
        
        # Small delay between prompts
        if i < total_files:
            time.sleep(2)
    
    # Final summary
    print("\n" + "=" * 50)
    print("🎉 Processing Complete!")
    print(f"📈 Successfully processed: {completed}/{total_files}")
    print(f"⏰ Total time: {format_time(total_time)}")
    
    if completed > 0:
        print(f"📊 Average time per prompt: {format_time(total_time / completed)}")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n⚡ Process interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n💥 Unexpected error: {e}")
        sys.exit(1)