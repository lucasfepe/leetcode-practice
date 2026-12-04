"""
Problem: 1480 - Running Sum of 1d Array
Easy | Array, Prefix Sum | https://leetcode.com/problems/running-sum-of-1d-array/

Given an array nums. We define a running sum of an array as runningSum[i] =
sum(nums[0]…nums[i]).

Return the running sum of nums.

Examples:
    Example 1:
        Input:  nums = [1,2,3,4]
        Output: [1,3,6,10]
        Explanation: Running sum is obtained as follows: [1, 1+2, 1+2+3,
            1+2+3+4].

    Example 2:
        Input:  nums = [1,1,1,1,1]
        Output: [1,2,3,4,5]
        Explanation: Running sum is obtained as follows: [1, 1+1, 1+1+1,
            1+1+1+1, 1+1+1+1+1].

    Example 3:
        Input:  nums = [3,1,2,10,1]
        Output: [3,4,6,16,17]

Constraints:
    - 1 <= nums.length <= 1000
    - -10^6 <= nums[i] <= 10^6

Plain-English plan:

start a loop that will stop when it reaches the end of the array. it starts at index 1 not 0 because the sum of one number is always itself.
each iteration of the loop will  assign the sum of the current element plus the previous element to the current element. this way each element will be a running sum of the
original array
when the loop is over return the original array which is now a running sum


Time: it will iterate over each element in the array once and do some math so time complexity is O(n)
Space: it will not take any extra space just reuse the incoming array so O(1)
"""


class Solution(object):
    def runningSum(self, nums):
        """
        :type nums: List[int]
        :rtype: List[int]
        """
        length = len(nums)
        index = 1
        while index < length:
            nums[index] = nums[index] + nums[index-1]
            index += 1
        return nums


if __name__ == "__main__":
    s = Solution()

    # Example 1
    nums = [1, 2, 3, 4]
    result = s.runningSum(nums)
    assert result == [1, 3, 6, 10], result

    # Example 2
    nums = [1, 1, 1, 1, 1]
    result = s.runningSum(nums)
    assert result == [1, 2, 3, 4, 5], result

    # Example 3
    nums = [3, 1, 2, 10, 1]
    result = s.runningSum(nums)
    assert result == [3, 4, 6, 16, 17], result

    print("All tests passed")
